import { execFile } from 'node:child_process';
import * as http from 'node:http';
import { promisify } from 'node:util';
import * as vscode from 'vscode';
import {
  DiscoveredEndpoint,
  IIntegrationProbe,
  PromptInjectionResult,
  RpcProbeResult,
} from '../interfaces';

const execFileAsync = promisify(execFile);

function maskSensitiveFlags(cmdLine: string): {
  maskedFlags: string[];
  csrfToken?: string;
  rpcPort?: number;
  cdpPort?: number;
} {
  const tokens = cmdLine.match(/(?:[^\s"]+|"[^"]*")+/g) ?? [];
  const maskedFlags: string[] = [];
  let csrfToken: string | undefined;
  let rpcPort: number | undefined;
  let cdpPort: number | undefined;

  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (!t.startsWith('-')) {
      continue;
    }

    if (/csrf|token|secret|auth/i.test(t)) {
      const eqIdx = t.indexOf('=');
      if (eqIdx !== -1) {
        const key = t.slice(0, eqIdx);
        csrfToken = csrfToken ?? t.slice(eqIdx + 1).replace(/^"|"$/g, '');
        maskedFlags.push(`${key}=***MASKED***`);
      } else {
        const next = tokens[i + 1];
        if (next && !next.startsWith('-')) {
          csrfToken = csrfToken ?? next.replace(/^"|"$/g, '');
          maskedFlags.push(`${t} ***MASKED***`);
          i++;
        } else {
          maskedFlags.push(t);
        }
      }
      continue;
    }

    const portMatch = t.match(/^--?(?:extension_server_port|lsp_port|server_port|port)=(\d+)$/i);
    if (portMatch) {
      rpcPort = Number(portMatch[1]);
    }
    const cdpMatch = t.match(/^--remote-debugging-port=(\d+)$/i);
    if (cdpMatch) {
      cdpPort = Number(cdpMatch[1]);
    }

    maskedFlags.push(t);
  }

  return { maskedFlags, csrfToken, rpcPort, cdpPort };
}

function httpRequest(
  port: number,
  method: 'GET' | 'POST',
  reqPath: string,
  headers: Record<string, string> = {},
  body?: string
): Promise<{ statusCode: number; body: string }> {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: '127.0.0.1',
        port,
        path: reqPath,
        method,
        headers,
        timeout: 2500,
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on('data', (c: Buffer) => chunks.push(c));
        res.on('end', () => {
          resolve({
            statusCode: res.statusCode ?? 0,
            body: Buffer.concat(chunks).toString('utf8').slice(0, 65536),
          });
        });
      }
    );
    req.on('error', reject);
    req.on('timeout', () => {
      req.destroy(new Error('Request timeout'));
    });
    if (body) {
      req.write(body);
    }
    req.end();
  });
}

interface CdpTarget {
  id: string;
  title?: string;
  type?: string;
  url?: string;
  webSocketDebuggerUrl?: string;
}

function cdpEvaluate(wsUrl: string, expression: string): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const WsCtor = (globalThis as unknown as { WebSocket?: new (url: string) => {
      addEventListener: (ev: string, fn: (e: { data?: unknown }) => void) => void;
      send: (data: string) => void;
      close: () => void;
    } }).WebSocket;

    if (!WsCtor) {
      reject(new Error('Global WebSocket is not available in this extension host runtime.'));
      return;
    }

    const ws = new WsCtor(wsUrl);
    const timer = setTimeout(() => {
      try { ws.close(); } catch { /* ignore */ }
      reject(new Error('CDP WebSocket evaluation timed out'));
    }, 5000);

    ws.addEventListener('open', () => {
      ws.send(
        JSON.stringify({
          id: 1,
          method: 'Runtime.evaluate',
          params: {
            expression,
            returnByValue: true,
            awaitPromise: true,
          },
        })
      );
    });

    ws.addEventListener('message', (event) => {
      try {
        const msg = JSON.parse(String(event.data)) as {
          id?: number;
          result?: { result?: { value?: unknown }; exceptionDetails?: unknown };
          error?: unknown;
        };
        if (msg.id === 1) {
          clearTimeout(timer);
          ws.close();
          if (msg.error || msg.result?.exceptionDetails) {
            reject(new Error(JSON.stringify(msg.error ?? msg.result?.exceptionDetails)));
          } else {
            resolve(msg.result?.result?.value);
          }
        }
      } catch (err) {
        clearTimeout(timer);
        ws.close();
        reject(err);
      }
    });

    ws.addEventListener('error', (err) => {
      clearTimeout(timer);
      reject(new Error(`CDP WebSocket error: ${JSON.stringify(err)}`));
    });
  });
}

/**
 * Unofficial/undocumented probe implementation for Phase 0 Steps 3 & 4.
 */
export class UnofficialIntegrationProbe implements IIntegrationProbe {
  async discoverEndpoints(): Promise<DiscoveredEndpoint[]> {
    // Use netstat -ano + Get-CimInstance with InputFormat None to avoid CLIXML hangs
    const psScript = [
      '$ErrorActionPreference = "Stop"',
      '$ProgressPreference = "SilentlyContinue"',
      '$listenMap = @{}',
      'netstat -ano -p TCP | ForEach-Object {',
      '  if ($_ -match "^\\s*TCP\\s+\\S+:(\\d+)\\s+\\S+\\s+LISTENING\\s+(\\d+)") {',
      '    $port = [int]$matches[1]; $p = [int]$matches[2]',
      '    if (-not $listenMap.ContainsKey($p)) { $listenMap[$p] = @() }',
      '    if ($listenMap[$p] -notcontains $port) { $listenMap[$p] += $port }',
      '  }',
      '}',
      '$procs = Get-CimInstance Win32_Process | Where-Object { $_.Name -match "language_server|antigravity" -or $_.CommandLine -match "antigravity|remote-debugging-port" }',
      '$out = @()',
      'foreach ($p in $procs) {',
      '  $pidInt = [int]$p.ProcessId',
      '  $ports = if ($listenMap.ContainsKey($pidInt)) { @($listenMap[$pidInt]) } else { @() }',
      '  $out += [PSCustomObject]@{ pid = $pidInt; name = $p.Name; cmd = $p.CommandLine; ports = $ports }',
      '}',
      'if ($out.Count -eq 0) { "[]" } else { $out | ConvertTo-Json -Depth 4 }',
    ].join('; ');

    const encoded = Buffer.from(psScript, 'utf16le').toString('base64');
    const { stdout } = await execFileAsync(
      'powershell',
      ['-NoProfile', '-NonInteractive', '-InputFormat', 'None', '-OutputFormat', 'Text', '-EncodedCommand', encoded],
      { timeout: 10000 }
    );

    const trimmed = stdout.trim();
    if (!trimmed) {
      return [];
    }

    const rawParsed = JSON.parse(trimmed) as
      | { pid: number; name: string; cmd: string; ports: number[] }
      | Array<{ pid: number; name: string; cmd: string; ports: number[] }>;
    const list = Array.isArray(rawParsed) ? rawParsed : [rawParsed];

    return list.map((item) => {
      const cmd = item.cmd ?? '';
      const { maskedFlags, csrfToken, rpcPort, cdpPort } = maskSensitiveFlags(cmd);
      const ports = Array.isArray(item.ports) ? item.ports : [];
      if (cdpPort && !ports.includes(cdpPort)) {
        ports.push(cdpPort);
      }

      let kind: DiscoveredEndpoint['kind'] = 'daemon';
      if (/language_server|agy\.exe/i.test(item.name) && ports.length > 0) {
        kind = 'language_server';
      } else if (cdpPort !== undefined) {
        kind = 'cdp';
      }

      return {
        kind,
        pid: item.pid,
        processName: item.name,
        ports,
        hasCsrfToken: Boolean(csrfToken),
        commandLineFlags: maskedFlags,
        internalMeta: {
          csrfToken,
          rpcPort,
          cdpPort,
        },
      };
    });
  }

  async probeReadOnly(endpoints: DiscoveredEndpoint[]): Promise<RpcProbeResult[]> {
    const results: RpcProbeResult[] = [];

    for (const ep of endpoints) {
      if (ep.internalMeta?.cdpPort) {
        const port = ep.internalMeta.cdpPort;
        try {
          const res = await httpRequest(port, 'GET', '/json/list');
          results.push({
            endpointKind: `cdp:${port}`,
            reachable: res.statusCode === 200,
            protocolGuess: 'Chrome DevTools Protocol (HTTP/WS)',
            authRequired: false,
            statusCode: res.statusCode,
            details: res.body,
          });
        } catch (err) {
          results.push({
            endpointKind: `cdp:${port}`,
            reachable: false,
            authRequired: false,
            details: String(err),
          });
        }
      }

      if (ep.kind === 'language_server') {
        for (const port of ep.ports) {
          try {
            const noAuthRes = await httpRequest(port, 'GET', '/');
            const headers: Record<string, string> = {};
            if (ep.internalMeta?.csrfToken) {
              headers['x-codeium-csrf-token'] = ep.internalMeta.csrfToken;
            }
            const withAuthRes =
              Object.keys(headers).length > 0
                ? await httpRequest(port, 'GET', '/', headers)
                : undefined;

            results.push({
              endpointKind: `language_server:${port}`,
              reachable: true,
              protocolGuess: 'HTTP / Connect / gRPC-Web',
              authRequired: noAuthRes.statusCode === 401 || noAuthRes.statusCode === 403 || ep.hasCsrfToken,
              statusCode: withAuthRes?.statusCode ?? noAuthRes.statusCode,
              details: `GET / -> ${noAuthRes.statusCode} | with CSRF -> ${withAuthRes?.statusCode ?? 'N/A'} | sample: ${(withAuthRes?.body ?? noAuthRes.body).slice(0, 200)}`,
            });
          } catch (err) {
            results.push({
              endpointKind: `language_server:${port}`,
              reachable: false,
              authRequired: ep.hasCsrfToken,
              details: String(err),
            });
          }
        }
      }
    }

    return results;
  }

  async sendIsolatedPrompt(
    endpoints: DiscoveredEndpoint[],
    promptText: string,
    sessionId?: string
  ): Promise<PromptInjectionResult> {
    // Check discovered CDP port or default 9222
    let cdpPort = endpoints.find((e) => e.internalMeta?.cdpPort)?.internalMeta?.cdpPort;
    if (!cdpPort) {
      try {
        const probe = await httpRequest(9222, 'GET', '/json/list');
        if (probe.statusCode === 200) {
          cdpPort = 9222;
        }
      } catch {
        // 9222 not listening
      }
    }

    if (cdpPort) {
      try {
        const res = await httpRequest(cdpPort, 'GET', '/json/list');
        const targets = JSON.parse(res.body) as CdpTarget[];
        // Prefer webview/iframe/page targets that look like Antigravity agent/chat
        const candidates = targets.filter(
          (t) =>
            t.webSocketDebuggerUrl &&
            (t.type === 'webview' || t.type === 'iframe' || t.type === 'page')
        );

        const targetSummaries = candidates.map((t) => `${t.type}:${t.title ?? ''}:${t.url ?? ''}`);
        const jsExpr = `(() => {
          const text = ${JSON.stringify(promptText)};
          const editables = Array.from(document.querySelectorAll('[contenteditable="true"], textarea, [role="textbox"]'))
            .map((el) => {
              const r = el.getBoundingClientRect();
              return {
                el,
                tag: el.tagName,
                id: el.id || '',
                cls: typeof el.className === 'string' ? el.className : '',
                role: el.getAttribute('role') || '',
                aria: el.getAttribute('aria-label') || '',
                placeholder: el.getAttribute('placeholder') || el.getAttribute('data-placeholder') || '',
                w: Math.round(r.width),
                h: Math.round(r.height),
                x: Math.round(r.x),
                y: Math.round(r.y)
              };
            })
            .filter((info) => info.w > 80 && info.h > 16 && !info.cls.includes('inputarea') && !info.cls.includes('xterm'));

          // Prefer Agent chat inputs (contenteditable or chat-related placeholder/aria)
          const chatEl = editables.find((i) =>
            /ask|chat|agent|prompt|message|cascade/i.test(i.placeholder + ' ' + i.aria + ' ' + i.cls)
          ) || editables.find((i) => i.tag !== 'TEXTAREA') || editables[0];

          if (chatEl) {
            const el = chatEl.el;
            el.focus();
            if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
              const proto = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value');
              if (proto && proto.set) { proto.set.call(el, text); } else { el.value = text; }
              el.dispatchEvent(new Event('input', { bubbles: true }));
            } else {
              document.execCommand('insertText', false, text);
              if (!el.textContent || !el.textContent.includes(text)) {
                el.textContent = text;
                el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: text }));
              }
            }
            el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
            const { el: _omit, ...meta } = chatEl;
            return { matched: true, chosen: meta, totalVisibleEditables: editables.length, title: document.title, url: location.href };
          }
          return { matched: false, visibleEditables: editables.map(({ el: _o, ...m }) => m), title: document.title, url: location.href };
        })()`;

        const evalResults: Array<{ target: string; result: unknown }> = [];
        // Sort so webview/iframe targets are checked before the main workbench page
        const sortedCandidates = [...candidates].sort((a, b) => {
          const score = (t: CdpTarget) => (t.type === 'webview' ? 0 : t.type === 'iframe' ? 1 : 2);
          return score(a) - score(b);
        });

        for (const t of sortedCandidates) {
          if (!t.webSocketDebuggerUrl) {
            continue;
          }
          try {
            const val = await cdpEvaluate(t.webSocketDebuggerUrl, jsExpr);
            evalResults.push({ target: `${t.type}:${t.title ?? t.id}`, result: val });
            if (val && typeof val === 'object' && (val as { matched?: boolean }).matched) {
              return {
                attemptedMethod: 'cdp',
                success: true,
                details: `CDP matched visible input on ${t.type} (${t.title ?? t.id}): ${JSON.stringify(val)}. All targets: ${targetSummaries.join(' | ')}`,
              };
            }
          } catch (evalErr) {
            evalResults.push({ target: `${t.type}:${t.title ?? t.id}`, result: String(evalErr) });
          }
        }

        return {
          attemptedMethod: 'cdp',
          success: false,
          details: `CDP port ${cdpPort} reachable. Targets (${candidates.length}): ${targetSummaries.join(' | ')}. Eval results: ${JSON.stringify(evalResults).slice(0, 500)}`,
        };
      } catch (err) {
        return {
          attemptedMethod: 'cdp',
          success: false,
          details: `CDP probe on port ${cdpPort} failed: ${String(err)}`,
        };
      }
    }

    const lsEp = endpoints.find((e) => e.kind === 'language_server' && e.ports.length > 0);
    return {
      attemptedMethod: lsEp ? 'rpc' : 'none',
      success: false,
      details: lsEp
        ? `No CDP port (9222) found. Language server discovered (PID ${lsEp.pid}, ports: ${lsEp.ports.join(', ')}) for session=${sessionId ?? 'active'}. Launch with "Run Phase 0 Extension (CDP 9222)" to test Tier 3.`
        : 'No CDP port (9222) or language_server endpoint discovered. Use "Run Phase 0 Extension (CDP 9222)" in Run & Debug.',
    };
  }
}

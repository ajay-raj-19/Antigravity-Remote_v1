import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { IIntegrationProbe } from './interfaces';
import { probeEnvironment } from './probes/environmentProbe';
import { probeConversationStore } from './probes/storeProbe';
import { UnofficialIntegrationProbe } from './probes/unofficialIntegrationProbe';

const integrationProbe: IIntegrationProbe = new UnofficialIntegrationProbe();

export function activate(context: vscode.ExtensionContext): void {
  const output = vscode.window.createOutputChannel('Antigravity Phase 0');

  const runDiagnosticsCmd = vscode.commands.registerCommand(
    'antigravitySpike.runDiagnostics',
    async () => {
      output.show(true);
      output.appendLine('=== Antigravity Remote — Phase 0 Diagnostics ===');
      output.appendLine(`Timestamp: ${new Date().toISOString()}`);
      output.appendLine('');

      try {
        output.appendLine('--- Step 1: Environment Probe ---');
        const envReport = await probeEnvironment();
        output.appendLine(JSON.stringify(envReport, null, 2));
        output.appendLine('');

        output.appendLine('--- Step 2: Conversation Store Probe (Read-Only) ---');
        const storeReport = await probeConversationStore();
        output.appendLine(JSON.stringify(storeReport, null, 2));
        output.appendLine('');

        output.appendLine('--- Step 3: Unofficial Endpoint Discovery & Read-Only Probe ---');
        const endpoints = await integrationProbe.discoverEndpoints();
        const sanitizedEndpoints = endpoints.map(({ internalMeta: _omit, ...rest }) => rest);
        output.appendLine('Discovered Endpoints:');
        output.appendLine(JSON.stringify(sanitizedEndpoints, null, 2));

        const rpcResults = await integrationProbe.probeReadOnly(endpoints);
        output.appendLine('Read-Only Probe Results:');
        output.appendLine(JSON.stringify(rpcResults, null, 2));

        // Save report to workspace root if open, else globalStorageUri
        const targetDir =
          vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ??
          context.globalStorageUri.fsPath;
        fs.mkdirSync(targetDir, { recursive: true });
        const reportPath = path.join(targetDir, 'phase0-diagnostics-report.json');
        fs.writeFileSync(
          reportPath,
          JSON.stringify(
            {
              generatedAt: new Date().toISOString(),
              environment: envReport,
              store: storeReport,
              endpoints: sanitizedEndpoints,
              rpcResults,
            },
            null,
            2
          ),
          'utf8'
        );
        output.appendLine('');
        output.appendLine(`Saved report to: ${reportPath}`);
        vscode.window.showInformationMessage(
          `Phase 0 Diagnostics complete. Report saved to ${path.basename(reportPath)}`
        );
      } catch (err) {
        output.appendLine(`ERROR: ${String(err)}`);
        vscode.window.showErrorMessage(`Phase 0 Diagnostics failed: ${String(err)}`);
      }
    }
  );

  const testPromptCmd = vscode.commands.registerCommand(
    'antigravitySpike.testPromptInjection',
    async () => {
      const promptText = await vscode.window.showInputBox({
        prompt: 'Enter a harmless test prompt for the isolated Phase 0 injection check',
        value: 'Phase 0 connectivity check: reply with OK only.',
      });
      if (!promptText) {
        return;
      }

      output.show(true);
      output.appendLine('=== Step 4: Isolated Prompt Injection Test ===');
      try {
        let endpoints: Awaited<ReturnType<typeof integrationProbe.discoverEndpoints>> = [];
        try {
          endpoints = await integrationProbe.discoverEndpoints();
        } catch (epErr) {
          output.appendLine(`Endpoint discovery warning (non-fatal for Tier 1): ${String(epErr)}`);
        }
        const result = await integrationProbe.sendIsolatedPrompt(endpoints, promptText);
        output.appendLine(JSON.stringify(result, null, 2));
        vscode.window.showInformationMessage(
          `Phase 0 Prompt Test (${result.attemptedMethod}): ${result.success ? 'SUCCESS' : 'NOT SENT — see Output'}`
        );
      } catch (err) {
        output.appendLine(`ERROR: ${String(err)}`);
        vscode.window.showErrorMessage(`Phase 0 Prompt Test failed: ${String(err)}`);
      }
    }
  );

  context.subscriptions.push(output, runDiagnosticsCmd, testPromptCmd);
}

export function deactivate(): void {
  // No persistent background resources
}

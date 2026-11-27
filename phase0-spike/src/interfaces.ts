/**
 * Clean interfaces isolating official/read-only probes (Steps 1-2) from
 * unofficial, undocumented runtime probes (Steps 3-4).
 */

export interface EnvironmentReport {
  appName: string;
  appRoot: string;
  vscodeVersion: string;
  productJsonVersion?: string;
  productJsonName?: string;
  isAntigravityIde: boolean;
  antigravityExtensionCount: number;
  antigravityCommandSample: string[];
  antigravityEnvKeys: string[];
  notes: string[];
}

export interface SessionMetadata {
  id: string;
  source: 'sqlite' | 'conversations_dir' | 'brain_dir';
  title?: string;
  timestamp?: string;
  status?: string;
  raw?: Record<string, unknown>;
}

export interface StoreReport {
  baseDir: string;
  exists: boolean;
  conversationsDirCount: number;
  brainDirCount: number;
  sqliteDbPath?: string;
  sqliteTables: string[];
  sessions: SessionMetadata[];
  errors: string[];
}

export interface DiscoveredEndpoint {
  kind: 'language_server' | 'cdp' | 'daemon';
  pid: number;
  processName: string;
  ports: number[];
  hasCsrfToken: boolean;
  commandLineFlags: string[];
  /** Raw sensitive values (like CSRF token) kept in memory only, masked in logs */
  internalMeta?: {
    csrfToken?: string;
    rpcPort?: number;
    cdpPort?: number;
  };
}

export interface RpcProbeResult {
  endpointKind: string;
  reachable: boolean;
  protocolGuess?: string;
  authRequired: boolean;
  statusCode?: number;
  details: string;
}

export interface PromptInjectionResult {
  attemptedMethod: 'ide_command' | 'rpc' | 'cdp' | 'none';
  success: boolean;
  details: string;
}

/**
 * Explicitly isolated interface for unofficial/undocumented Steps 3 & 4.
 * Can be swapped out without touching the rest of the extension or future companion.
 */
export interface IIntegrationProbe {
  discoverEndpoints(): Promise<DiscoveredEndpoint[]>;
  probeReadOnly(endpoints: DiscoveredEndpoint[]): Promise<RpcProbeResult[]>;
  sendIsolatedPrompt(
    endpoints: DiscoveredEndpoint[],
    promptText: string,
    sessionId?: string
  ): Promise<PromptInjectionResult>;
}

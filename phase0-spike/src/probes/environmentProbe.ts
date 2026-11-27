import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { EnvironmentReport } from '../interfaces';

/**
 * Step 1: Confirm the extension is running inside Antigravity IDE (not vanilla VS Code)
 * and record the exact installed IDE version and exposed surfaces.
 */
export async function probeEnvironment(): Promise<EnvironmentReport> {
  const notes: string[] = [];
  let productJsonVersion: string | undefined;
  let productJsonName: string | undefined;

  const productJsonPath = path.join(vscode.env.appRoot, 'product.json');
  try {
    if (fs.existsSync(productJsonPath)) {
      const raw = fs.readFileSync(productJsonPath, 'utf8');
      const parsed = JSON.parse(raw) as Record<string, unknown>;
      productJsonVersion =
        (parsed.antigravityVersion as string | undefined) ??
        (parsed.ideVersion as string | undefined) ??
        (parsed.version as string | undefined);
      productJsonName =
        (parsed.nameShort as string | undefined) ??
        (parsed.applicationName as string | undefined) ??
        (parsed.nameLong as string | undefined);
    } else {
      notes.push(`product.json not found at ${productJsonPath}`);
    }
  } catch (err) {
    notes.push(`Failed reading product.json: ${String(err)}`);
  }

  const agExtensions = vscode.extensions.all.filter((ext) =>
    /antigravity|gemini|google|cascade/i.test(ext.id)
  );

  const allCommands = await vscode.commands.getCommands(true);
  const agCommands = allCommands.filter((cmd) =>
    /antigravity|cascade|agy|gemini/i.test(cmd)
  );
  const approvalOrPromptCommands = allCommands.filter((cmd) =>
    /(antigravity|cascade).*(prompt|send|accept|reject|approve|deny|session|conversation|model)/i.test(cmd)
  );

  const agEnvKeys = Object.keys(process.env).filter((k) =>
    /antigravity|gemini|agy/i.test(k)
  );

  const isAntigravityIde =
    /antigravity/i.test(vscode.env.appName) ||
    /antigravity/i.test(productJsonName ?? '') ||
    agExtensions.some((e) => /antigravity/i.test(e.id));

  if (!isAntigravityIde) {
    notes.push(
      'Warning: Host does not appear to be Antigravity IDE (may be vanilla VS Code).'
    );
  }

  return {
    appName: vscode.env.appName,
    appRoot: vscode.env.appRoot,
    vscodeVersion: vscode.version,
    productJsonVersion,
    productJsonName,
    isAntigravityIde,
    antigravityExtensionCount: agExtensions.length,
    antigravityCommandSample: [...new Set([...approvalOrPromptCommands, ...agCommands])].slice(0, 60),
    antigravityEnvKeys: agEnvKeys,
    notes,
  };
}

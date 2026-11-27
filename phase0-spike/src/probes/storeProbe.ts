import { execFile } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { promisify } from 'node:util';
import { SessionMetadata, StoreReport } from '../interfaces';

const execFileAsync = promisify(execFile);

/**
 * Step 2: Read-only inspection of ~/.gemini/antigravity/ conversation store.
 * Never writes to or locks IDE files.
 */
export async function probeConversationStore(): Promise<StoreReport> {
  const baseDir = path.join(os.homedir(), '.gemini', 'antigravity');
  const errors: string[] = [];
  const sessions: SessionMetadata[] = [];
  const sqliteTables: string[] = [];

  if (!fs.existsSync(baseDir)) {
    return {
      baseDir,
      exists: false,
      conversationsDirCount: 0,
      brainDirCount: 0,
      sqliteTables,
      sessions,
      errors: [`Directory does not exist: ${baseDir}`],
    };
  }

  const convDir = path.join(baseDir, 'conversations');
  const brainDir = path.join(baseDir, 'brain');
  let conversationsDirCount = 0;
  let brainDirCount = 0;

  try {
    if (fs.existsSync(convDir)) {
      const entries = fs.readdirSync(convDir, { withFileTypes: true });
      conversationsDirCount = entries.length;
      const withStats = entries
        .map((e) => {
          const full = path.join(convDir, e.name);
          const stat = fs.statSync(full);
          return { name: e.name, mtime: stat.mtime, size: stat.size };
        })
        .sort((a, b) => b.mtime.getTime() - a.mtime.getTime())
        .slice(0, 10);

      for (const item of withStats) {
        sessions.push({
          id: item.name.replace(/\.(pb|db|json)$/i, ''),
          source: 'conversations_dir',
          timestamp: item.mtime.toISOString(),
          status: `file (${item.size} bytes)`,
        });
      }
    }
  } catch (err) {
    errors.push(`Error reading conversations dir: ${String(err)}`);
  }

  try {
    if (fs.existsSync(brainDir)) {
      const entries = fs.readdirSync(brainDir, { withFileTypes: true });
      const dirs = entries.filter((e) => e.isDirectory());
      brainDirCount = dirs.length;
      const withStats = dirs
        .map((d) => {
          const full = path.join(brainDir, d.name);
          const stat = fs.statSync(full);
          return { name: d.name, mtime: stat.mtime };
        })
        .sort((a, b) => b.mtime.getTime() - a.mtime.getTime())
        .slice(0, 10);

      for (const item of withStats) {
        sessions.push({
          id: item.name,
          source: 'brain_dir',
          timestamp: item.mtime.toISOString(),
          status: 'brain directory present',
        });
      }
    }
  } catch (err) {
    errors.push(`Error reading brain dir: ${String(err)}`);
  }

  const sqliteDbPath = path.join(baseDir, 'conversation_summaries.db');
  if (fs.existsSync(sqliteDbPath)) {
    try {
      const pyScript = [
        'import json, sqlite3, sys',
        'db_path = sys.argv[1]',
        'conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)',
        'conn.row_factory = sqlite3.Row',
        'cur = conn.cursor()',
        'tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type=\'table\' AND name NOT LIKE \'%_fts%\'").fetchall()]',
        'rows_out = {}',
        'for t in tables:',
        '    try:',
        '        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]',
        '        try:',
        '            data = [dict(r) for r in cur.execute(f"SELECT * FROM {t} ORDER BY rowid DESC LIMIT 10").fetchall()]',
        '        except Exception:',
        '            data = [dict(r) for r in cur.execute(f"SELECT * FROM {t} LIMIT 10").fetchall()]',
        '        for d in data:',
        '            d.pop("raw_summary", None)',
        '        rows_out[t] = {"columns": cols, "rows": data}',
        '    except Exception as ex:',
        '        rows_out[t] = {"error": str(ex)}',
        'print(json.dumps({"tables": tables, "data": rows_out}, default=str))',
      ].join('\n');

      const { stdout } = await execFileAsync('python', ['-c', pyScript, sqliteDbPath], {
        timeout: 5000,
      });
      const parsed = JSON.parse(stdout) as {
        tables: string[];
        data: Record<string, { columns?: string[]; rows?: Record<string, unknown>[]; error?: string }>;
      };
      sqliteTables.push(...parsed.tables);

      for (const [tableName, info] of Object.entries(parsed.data)) {
        if (info.error) {
          errors.push(`SQLite table ${tableName}: ${info.error}`);
          continue;
        }
        for (const row of info.rows ?? []) {
          const id = String(
            row.id ?? row.conversation_id ?? row.cascade_id ?? `${tableName}_row`
          );
          const title = row.title ?? row.summary ?? row.name;
          const timestamp = row.updated_at ?? row.created_at ?? row.last_modified_time;
          const status = row.status ?? row.state;
          sessions.push({
            id,
            source: 'sqlite',
            title: title ? String(title).slice(0, 120) : undefined,
            timestamp: timestamp ? String(timestamp) : undefined,
            status: status ? String(status) : `table:${tableName}`,
            raw: row,
          });
        }
      }
    } catch (err) {
      errors.push(
        `SQLite read-only probe failed (is python on PATH?): ${String(err)}`
      );
    }
  } else {
    errors.push(`conversation_summaries.db not found at ${sqliteDbPath}`);
  }

  return {
    baseDir,
    exists: true,
    conversationsDirCount,
    brainDirCount,
    sqliteDbPath: fs.existsSync(sqliteDbPath) ? sqliteDbPath : undefined,
    sqliteTables,
    sessions,
    errors,
  };
}

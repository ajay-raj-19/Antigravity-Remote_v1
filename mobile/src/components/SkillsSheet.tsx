import { useMemo, useState } from 'react';
import { SkillItem, SlashCommandItem } from '../lib/CompanionContext';
import { CloseIcon, SearchIcon, SparklesIcon } from './Icons';

interface SkillsSheetProps {
  open: boolean;
  commands: SlashCommandItem[];
  skills: SkillItem[];
  onClose: () => void;
  onInsertCommand: (cmd: string) => void;
}

export default function SkillsSheet({
  open,
  commands,
  skills,
  onClose,
  onInsertCommand,
}: SkillsSheetProps) {
  const [query, setQuery] = useState('');
  const [tab, setTab] = useState<'all' | 'commands' | 'skills'>('all');

  const filteredCommands = useMemo(() => {
    if (tab === 'skills') return [];
    const q = query.trim().toLowerCase();
    return commands.filter(
      (c) => c.name.toLowerCase().includes(q) || c.description.toLowerCase().includes(q)
    );
  }, [commands, query, tab]);

  const filteredSkills = useMemo(() => {
    if (tab === 'commands') return [];
    const q = query.trim().toLowerCase();
    const matched = skills.filter(
      (s) => s.name.toLowerCase().includes(q) || s.description.toLowerCase().includes(q)
    );
    return matched.slice(0, 60);
  }, [skills, query, tab]);

  if (!open) return null;

  return (
    <>
      <div className="sheet-backdrop" onClick={onClose} aria-hidden="true" />
      <div
        className="model-sheet open skills-sheet"
        role="dialog"
        aria-label="Commands and Installed Skills"
      >
        <div className="sheet-handle" />
        <div className="sheet-header">
          <div className="drawer-title-wrap">
            <SparklesIcon className="w-4 h-4 text-sky" />
            <span className="sheet-title">
              Commands &amp; Skills ({skills.length})
            </span>
          </div>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}>
            <CloseIcon className="w-4 h-4" />
          </button>
        </div>

        <div className="skills-controls">
          <div className="drawer-search-wrap">
            <SearchIcon className="w-3.5 h-3.5 drawer-search-icon" />
            <input
              type="text"
              className="drawer-search-input"
              placeholder="Search slash commands or skills..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          <div className="skills-tabs">
            {(['all', 'commands', 'skills'] as const).map((t) => (
              <button
                key={t}
                type="button"
                className={`skills-tab-btn ${tab === t ? 'active' : ''}`}
                onClick={() => setTab(t)}
              >
                {t === 'all'
                  ? 'All'
                  : t === 'commands'
                  ? `Commands (${commands.length})`
                  : `Skills (${skills.length})`}
              </button>
            ))}
          </div>
        </div>

        <div className="skills-list">
          {filteredCommands.length > 0 && (
            <div>
              <div className="drawer-group-label">Slash Commands</div>
              {filteredCommands.map((cmd) => (
                <button
                  key={cmd.name}
                  type="button"
                  className="skill-row-btn"
                  onClick={() => {
                    onInsertCommand(`${cmd.name} `);
                    onClose();
                  }}
                >
                  <div className="skill-row-name">{cmd.name}</div>
                  {cmd.description && <div className="skill-row-desc">{cmd.description}</div>}
                </button>
              ))}
            </div>
          )}

          {filteredSkills.length > 0 && (
            <div>
              <div className="drawer-group-label">
                Installed Skills {skills.length > 60 && !query.trim() ? '(Showing first 60)' : ''}
              </div>
              {filteredSkills.map((sk) => (
                <button
                  key={sk.name}
                  type="button"
                  className="skill-row-btn"
                  onClick={() => {
                    onInsertCommand(`${sk.command} `);
                    onClose();
                  }}
                >
                  <div className="skill-row-top">
                    <span className="skill-row-name">{sk.name}</span>
                    <span className="skill-row-cmd">{sk.command}</span>
                  </div>
                  {sk.description && <div className="skill-row-desc">{sk.description}</div>}
                </button>
              ))}
            </div>
          )}

          {filteredCommands.length === 0 && filteredSkills.length === 0 && (
            <p className="drawer-empty">No matching commands or skills</p>
          )}
        </div>
      </div>
    </>
  );
}

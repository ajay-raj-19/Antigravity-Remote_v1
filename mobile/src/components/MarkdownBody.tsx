import React, { useState } from 'react';
import { CheckIcon, ChevronDownIcon, CopyIcon, FileCodeIcon, SparklesIcon } from './Icons';

interface MarkdownBodyProps {
  content: string;
  onCopy?: (text: string) => void;
}

type Block =
  | { type: 'code'; lang: string; content: string }
  | { type: 'text'; content: string };

const STATUS_LINE_RE =
  /^(?:Worked for\s+\S+|Thought for\s+\S+|Running\b.*|Reading\b.*|Editing\b.*|Explored\b.*|Searching\b.*|Verified\b.*|\d+[mh]\s+\d+[ms]|\d+s)$/i;

const FILE_NAME_ONLY_RE =
  /^[A-Za-z0-9_.-]+\.(?:py|tsx?|jsx?|css|html|json|md|ps1|sql|db|mjs|ya?ml)$/i;

function extractLeadingStatusLines(raw: string): { statusLines: string[]; body: string } {
  const lines = raw.split(/\r?\n/);
  const statusLines: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const trimmed = lines[i].trim();
    if (!trimmed) {
      if (statusLines.length > 0 && i + 1 < lines.length && STATUS_LINE_RE.test(lines[i + 1].trim())) {
        i++;
        continue;
      }
      if (statusLines.length > 0) {
        i++;
        break;
      }
      i++;
      continue;
    }
    if (STATUS_LINE_RE.test(trimmed)) {
      statusLines.push(trimmed);
      i++;
      continue;
    }
    break;
  }

  if (statusLines.length === 0) {
    return { statusLines: [], body: raw };
  }
  const rest = lines.slice(i).join('\n').trim();
  if (!rest) {
    // Message consists solely of live progress lines
    return { statusLines, body: '' };
  }
  return { statusLines, body: rest };
}

function extractResultPills(text: string): string[] {
  const pills: string[] = [];
  const seen = new Set<string>();
  const add = (label: string) => {
    const key = label.toLowerCase();
    if (!seen.has(key) && pills.length < 4) {
      seen.add(key);
      pills.push(label);
    }
  };

  const turnsMatch = text.match(/\b(\d+\s+(?:ordered\s+)?turns?)\b/i);
  if (turnsMatch) add(turnsMatch[1].replace(/\s+ordered\s+/i, ' '));

  if (/\b(?:vite\s+build|mobile\s+PWA\s+build|PWA\s+built|npm\s+run\s+build)\b[^.\n]*(?:exit(?:ed)?\s*0|passed|succeeded|OK)/i.test(text)) {
    add('Build OK');
  }

  const testRatio = text.match(/\b(\d+\/\d+\s+tests?)\b/i);
  const testPassed = text.match(/\b(\d+\s+(?:companion\s+)?tests?\s+passed|\d+\s+passed)\b/i);
  if (testRatio) {
    add(testRatio[1]);
  } else if (testPassed) {
    const num = testPassed[1].match(/\d+/)?.[0];
    if (num) add(`${num}/${num} tests`);
  }

  return pills;
}

function splitFencedCode(text: string): Block[] {
  const blocks: Block[] = [];
  const regex = /```([a-zA-Z0-9_+-]*)[ \t]*\r?\n([\s\S]*?)```/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      const before = text.slice(lastIndex, match.index);
      if (before.trim()) {
        blocks.push({ type: 'text', content: before });
      }
    }
    blocks.push({
      type: 'code',
      lang: (match[1] || 'text').trim(),
      content: match[2].replace(/\r?\n$/, ''),
    });
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < text.length) {
    const rest = text.slice(lastIndex);
    if (rest.trim()) {
      blocks.push({ type: 'text', content: rest });
    }
  }

  return blocks;
}

function renderInline(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRe =
    /(\[[^\]]+\]\([^)]+\)|`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|\b[A-Za-z0-9_.-]+\.(?:py|tsx?|jsx?|css|html|json|md|ps1|sql|db|mjs|ya?ml)\b)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > last) {
      nodes.push(text.slice(last, match.index));
    }
    const token = match[0];

    if (token.startsWith('[') && token.includes('](') && token.endsWith(')')) {
      const closeBracket = token.indexOf('](');
      const label = token.slice(1, closeBracket);
      if (FILE_NAME_ONLY_RE.test(label.trim())) {
        nodes.push(
          <span key={`fc-${key++}`} className="md-file-chip">
            <FileCodeIcon className="w-3 h-3 shrink-0" />
            <span>{label.trim()}</span>
          </span>
        );
      } else {
        nodes.push(
          <span key={`lk-${key++}`} className="md-link-label">
            {label}
          </span>
        );
      }
    } else if (token.startsWith('`') && token.endsWith('`')) {
      const inner = token.slice(1, -1);
      if (FILE_NAME_ONLY_RE.test(inner.trim())) {
        nodes.push(
          <span key={`fc-${key++}`} className="md-file-chip">
            <FileCodeIcon className="w-3 h-3 shrink-0" />
            <span>{inner.trim()}</span>
          </span>
        );
      } else {
        nodes.push(
          <code key={`c-${key++}`} className="md-inline-code">
            {inner}
          </code>
        );
      }
    } else if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(
        <strong key={`b-${key++}`} className="md-bold">
          {token.slice(2, -2)}
        </strong>
      );
    } else if (token.startsWith('*') && token.endsWith('*')) {
      nodes.push(
        <em key={`i-${key++}`} className="md-italic">
          {token.slice(1, -1)}
        </em>
      );
    } else {
      nodes.push(
        <span key={`f-${key++}`} className="md-file-chip">
          <FileCodeIcon className="w-3 h-3 shrink-0" />
          <span>{token}</span>
        </span>
      );
    }
    last = tokenRe.lastIndex;
  }

  if (last < text.length) {
    nodes.push(text.slice(last));
  }
  return nodes;
}

function renderListItem(rawText: string, idx: number, ordered: boolean) {
  const leadBoldMatch = rawText.match(/^\*\*([^*]+?)\*\*\s*(?:[:—–-]\s*)?(.*)$/);
  if (leadBoldMatch) {
    const title = leadBoldMatch[1].replace(/:$/, '').trim();
    const rest = leadBoldMatch[2].trim();
    return (
      <li key={idx} className="md-clean-item">
        <span className={`md-list-dot ${ordered ? 'ordered' : ''}`} />
        <div className="md-list-body">
          <div className="md-list-lead">{title}</div>
          {rest && <div className="md-list-desc">{renderInline(rest)}</div>}
        </div>
      </li>
    );
  }
  return (
    <li key={idx} className="md-clean-item">
      <span className={`md-list-dot ${ordered ? 'ordered' : ''}`} />
      <div className="md-list-body">
        <div className="md-list-desc">{renderInline(rawText)}</div>
      </div>
    </li>
  );
}

function CodeBlock({
  lang,
  content,
  onCopy,
}: {
  lang: string;
  content: string;
  onCopy?: (text: string) => void;
}) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    if (navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(content).catch(() => {});
    }
    onCopy?.(content);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div className="md-code-block">
      <div className="md-code-header">
        <span className="md-code-lang">{lang || 'text'}</span>
        <button type="button" className="md-copy-btn" onClick={handleCopy}>
          {copied ? <CheckIcon className="w-3 h-3" /> : <CopyIcon className="w-3 h-3" />}
          <span>{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre className="md-code-pre">
        <code>{content}</code>
      </pre>
    </div>
  );
}

function TextBlock({
  content,
  isFirstTextBlock,
  pills,
}: {
  content: string;
  isFirstTextBlock: boolean;
  pills: string[];
}) {
  const lines = content.split(/\r?\n/);
  const elements: React.ReactNode[] = [];
  let listItems: { ordered: boolean; text: string }[] = [];
  let listKey = 0;
  let renderedFirstPara = !isFirstTextBlock;
  let renderedPills = pills.length === 0 || !isFirstTextBlock;
  let hasContentAbove = !isFirstTextBlock;

  const flushList = () => {
    if (listItems.length === 0) return;
    const isOrdered = listItems[0].ordered;
    elements.push(
      <ul key={`list-${listKey++}`} className="md-clean-list">
        {listItems.map((item, idx) => renderListItem(item.text, idx, isOrdered))}
      </ul>
    );
    listItems = [];
    hasContentAbove = true;
  };

  lines.forEach((rawLine, idx) => {
    const line = rawLine.trimEnd();
    const bulletMatch = line.match(/^\s*[-*•]\s+(.+)$/);
    const orderedMatch = line.match(/^\s*\d+[.)]\s+(.+)$/);
    const headingMatch = line.match(/^(#{1,3})\s+(.+)$/);

    if (bulletMatch) {
      if (listItems.length > 0 && listItems[0].ordered) flushList();
      listItems.push({ ordered: false, text: bulletMatch[1] });
    } else if (orderedMatch) {
      if (listItems.length > 0 && !listItems[0].ordered) flushList();
      listItems.push({ ordered: true, text: orderedMatch[1] });
    } else {
      flushList();
      if (headingMatch) {
        const level = headingMatch[1].length;
        elements.push(
          <div
            key={`h-${idx}`}
            className={`md-heading md-h${level} ${hasContentAbove ? 'md-heading-divided' : ''}`}
          >
            {renderInline(headingMatch[2])}
          </div>
        );
        hasContentAbove = true;
      } else if (line.trim() === '') {
        // Vertical spacing handled via flex gap
      } else {
        const isLead = !renderedFirstPara;
        renderedFirstPara = true;
        elements.push(
          <p key={`p-${idx}`} className={isLead ? 'md-lead' : 'md-p'}>
            {renderInline(line)}
          </p>
        );
        hasContentAbove = true;
        if (isLead && !renderedPills && pills.length > 0) {
          renderedPills = true;
          elements.push(
            <div key={`pills-${idx}`} className="md-metric-pills">
              {pills.map((pill) => (
                <span key={pill} className="md-metric-pill">
                  {pill}
                </span>
              ))}
            </div>
          );
        }
      }
    }
  });

  flushList();
  return <>{elements}</>;
}

export default function MarkdownBody({ content, onCopy }: MarkdownBodyProps) {
  const [expanded, setExpanded] = useState(false);
  const { statusLines, body } = extractLeadingStatusLines(content);
  const pills = body ? extractResultPills(body) : [];
  const blocks = body ? splitFencedCode(body) : [];

  const primaryStatus =
    statusLines.find((l) => /^Worked for/i.test(l)) || statusLines[0] || '';
  const stepSuffix = statusLines.length > 1 ? ` · ${statusLines.length} steps` : '';

  let seenFirstText = false;

  return (
    <div className="md-body">
      {statusLines.length > 0 && (
        <div className="agent-progress-wrap">
          <button
            type="button"
            className="agent-progress-bar"
            onClick={() => setExpanded((v) => !v)}
            aria-expanded={expanded}
          >
            <div className="agent-progress-left">
              <SparklesIcon className="w-3.5 h-3.5 text-sky shrink-0" />
              <span className="agent-progress-label">
                {primaryStatus}
                {stepSuffix}
              </span>
            </div>
            <ChevronDownIcon
              className={`w-3.5 h-3.5 text-muted agent-progress-chevron ${expanded ? 'open' : ''}`}
            />
          </button>

          {expanded && (
            <div className="agent-progress-details">
              {statusLines.map((ln, idx) => (
                <div key={idx} className="agent-progress-step">
                  {ln}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {blocks.map((block, idx) => {
        if (block.type === 'code') {
          return <CodeBlock key={idx} lang={block.lang} content={block.content} onCopy={onCopy} />;
        }
        const isFirst = !seenFirstText;
        seenFirstText = true;
        return (
          <TextBlock
            key={idx}
            content={block.content}
            isFirstTextBlock={isFirst}
            pills={pills}
          />
        );
      })}
    </div>
  );
}

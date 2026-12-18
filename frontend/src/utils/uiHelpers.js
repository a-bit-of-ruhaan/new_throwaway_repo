export const LANGGRAPH_STEPS = [
  {
    id: 'inspect_repository',
    label: 'Inspect Repository',
    module: 'src/agent/inspector.py',
    desc: 'Checks allowlist, recent commits, ai-ready issues, stack, and OSV security advisories',
  },
  {
    id: 'plan_task',
    label: 'Plan Task',
    module: 'src/agent/nodes.py',
    desc: 'Gemini 4 selects a safe, minimal maintenance plan (or stops with no action)',
  },
  {
    id: 'prepare_branch',
    label: 'Prepare Branch',
    module: 'src/github_tools/git_ops.py',
    desc: 'Creates an isolated ai/<task>-YYYY-MM-DD feature branch; never touches main/master',
  },
  {
    id: 'generate_changes',
    label: 'Generate Changes (<=8 edits)',
    module: 'src/agent/nodes.py',
    desc: 'Generates validated full-file edits inside allowed paths only',
  },
  {
    id: 'verify_sandbox',
    label: 'Docker Sandbox Verification',
    module: 'src/sandbox/runner.py',
    desc: 'Runs tests inside a network-disabled, read-only container (UID 65534)',
  },
  {
    id: 'scan_secrets',
    label: 'Secret Scan',
    module: 'src/guards/secret_scanner.py',
    desc: 'Scans changed files for tokens, keys, and disallowed .env* files',
  },
  {
    id: 'publish_or_stop',
    label: 'Publish or Dry-Run Stop',
    module: 'src/github_tools/client.py',
    desc: 'Stops locally in Dry Run, or checks PR budget, pushes branch, and opens PR',
  },
  {
    id: 'report_run',
    label: 'Save Report & Notify',
    module: 'src/notifications/',
    desc: 'Saves JSON & Markdown artifacts and optionally notifies Discord',
  },
];

export const TASK_CHOICES = [
  {
    id: 'auto',
    label: 'Auto (Recommended)',
    short: 'Auto',
    desc: 'Let the AI pick the safest, highest-value maintenance task',
  },
  {
    id: 'docs_sync',
    label: 'Docs Sync',
    short: 'Docs Sync',
    desc: 'Keep README & docs aligned with actual code & commands',
  },
  {
    id: 'tests_hygiene',
    label: 'Tests Hygiene',
    short: 'Tests',
    desc: 'Add or stabilize unit tests without breaking existing behavior',
  },
  {
    id: 'dependency_update',
    label: 'Dependencies & Security',
    short: 'Deps & CVE',
    desc: 'Inspect pinned packages and OSV security advisories',
  },
  {
    id: 'issue_to_code',
    label: 'Issue to Code',
    short: 'Issue -> PR',
    desc: 'Implement an open GitHub issue labeled ai-ready (Draft PR)',
  },
];

export function getThemeTokens(palette) {
  if (palette === 'midnight') {
    return {
      sidebar: 'bg-[#1B1C1E]',
      canvas: 'bg-[#121315]',
      elevated: 'bg-[#1B1C1E]',
      elevated2: 'bg-[#25272A]',
      hover: 'hover:bg-[#25272A]',
      activeNav: 'bg-[#25272A] text-[#E6E6E9]',
      text: 'text-[#E6E6E9]',
      text2: 'text-[#A6AAB2]',
      text3: 'text-[#777B84]',
      border: 'border-white/[0.08]',
      divide: 'divide-white/[0.08]',
      accentBg: 'bg-[#A8C7FA] text-[#121315] hover:bg-[#BBD3FB]',
      accentText: 'text-[#A8C7FA]',
      accentSoft: 'bg-[#A8C7FA]/15 text-[#A8C7FA] border-[#A8C7FA]/30',
      accentHex: '#A8C7FA',
    };
  }
  return {
    sidebar: 'bg-[#171716]',
    canvas: 'bg-[#212120]',
    elevated: 'bg-[#2A2A28]',
    elevated2: 'bg-[#31312E]',
    hover: 'hover:bg-[#31312E]',
    activeNav: 'bg-[#2A2A28] text-[#ECEBE6]',
    text: 'text-[#ECEBE6]',
    text2: 'text-[#A8A7A0]',
    text3: 'text-[#7B7A74]',
    border: 'border-white/[0.08]',
    divide: 'divide-white/[0.08]',
    accentBg: 'bg-[#D97757] text-[#171716] hover:bg-[#E18466]',
    accentText: 'text-[#D97757]',
    accentSoft: 'bg-[#D97757]/15 text-[#E8987D] border-[#D97757]/30',
    accentHex: '#D97757',
  };
}

export function statusBadgeClass(outcome, th) {
  switch (outcome) {
    case 'PASS':
    case 'DRAFT':
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25';
    case 'DRY-RUN':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/25';
    case 'BLOCKED':
    case 'FAIL':
      return 'bg-rose-500/15 text-rose-300 border-rose-500/25';
    case 'RUNNING':
      return th.accentSoft;
    default:
      return `bg-white/[0.06] ${th.text2} border-white/[0.08]`;
  }
}

export function friendlyOutcomeLabel(run) {
  if (!run) return 'Unknown';
  if (run.outcome === 'RUNNING') return 'Running';
  if (run.outcome === 'DRY-RUN') return 'Dry Run';
  if (run.outcome === 'DRAFT') return `Draft PR${run.pr_number ? ` #${run.pr_number}` : ''}`;
  if (run.outcome === 'PASS') {
    if (run.status === 'pr_opened') return `PR${run.pr_number ? ` #${run.pr_number}` : ''}`;
    if (run.inspect_only) return 'Inspected';
    return 'No Action';
  }
  if (run.outcome === 'BLOCKED') return 'Blocked';
  if (run.outcome === 'FAIL') return 'Failed';
  if (run.outcome === 'CANCELLED') return 'Cancelled';
  return run.outcome || 'Done';
}

export function friendlyRunHeadline(run) {
  if (!run) return '';
  const shortRepo = (run.repo || '').split('/').pop() || run.repo;
  if (run.outcome === 'RUNNING') return `Running ${run.task} on ${shortRepo}...`;
  if (run.status === 'pr_opened') {
    return `${run.draft ? 'Opened Draft PR' : 'Opened PR'}${run.pr_number ? ` #${run.pr_number}` : ''} on ${shortRepo}`;
  }
  if (run.status === 'dry_run_passed') return `Dry-run preview passed on ${shortRepo}`;
  if (run.status === 'blocked_secret') return `Blocked secret leak safely on ${shortRepo}`;
  if (run.status === 'no_action') {
    return run.inspect_only
      ? `Read-only inspection finished on ${shortRepo}`
      : `No changes needed on ${shortRepo}`;
  }
  return `${run.outcome_detail || run.status} on ${shortRepo}`;
}

export function parseRunDate(timestamp) {
  if (!timestamp) return new Date();
  const normalized = timestamp.replace(' UTC', 'Z').replace(' ', 'T');
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? new Date() : d;
}

export function sidebarDateBucket(timestamp) {
  const d = parseRunDate(timestamp);
  const now = new Date();
  const todayUtc = now.toISOString().slice(0, 10);
  const yestUtc = new Date(now.getTime() - 86400000).toISOString().slice(0, 10);
  const day = d.toISOString().slice(0, 10);
  if (day === todayUtc) return 'Today';
  if (day === yestUtc) return 'Yesterday';
  return 'Earlier';
}

export function dateGroupLabel(timestamp) {
  const d = parseRunDate(timestamp);
  const bucket = sidebarDateBucket(timestamp);
  const formatted = d.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  });
  if (bucket === 'Today') return `Today — ${formatted}`;
  if (bucket === 'Yesterday') return `Yesterday — ${formatted}`;
  return formatted;
}

export function shortDateLabel(timestamp) {
  const d = parseRunDate(timestamp);
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
}

export function utcHourMinToLocalString(utcHour, utcMinute) {
  const d = new Date();
  d.setUTCHours(Number(utcHour || 0), Number(utcMinute || 0), 0, 0);
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${mm}`;
}

export function localTimeStringToUtc(localHHMM) {
  const [hStr, mStr] = (localHHMM || '03:00').split(':');
  const h = Number(hStr);
  const m = Number(mStr);
  if (Number.isNaN(h) || Number.isNaN(m)) return { utcHour: 3, utcMinute: 0 };
  const d = new Date();
  d.setHours(h, m, 0, 0);
  return { utcHour: d.getUTCHours(), utcMinute: d.getUTCMinutes() };
}

export function downloadTextFile(filename, content, mimeType = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

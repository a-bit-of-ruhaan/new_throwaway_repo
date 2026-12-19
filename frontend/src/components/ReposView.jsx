import React, { useMemo, useState } from 'react';
import {
  CheckSquare,
  FolderGit2,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Square,
  Unlock,
} from 'lucide-react';

export default function ReposView({
  th,
  reposMeta,
  ghAccount,
  ghLoading,
  onLoadGitHubRepos,
  onToggleOptIn,
  onAddManualRepo,
  onTogglePause,
  onToggleLock,
  onSelectAndRun,
}) {
  const [addOpen, setAddOpen] = useState(false);
  const [newRepoInput, setNewRepoInput] = useState('');
  const [newRepoErr, setNewRepoErr] = useState('');
  const [ghSearch, setGhSearch] = useState('');
  const [ghFilter, setGhFilter] = useState('all'); // all | selected | private | public

  const handleManualSubmit = async (e) => {
    e.preventDefault();
    const val = newRepoInput.trim();
    if (!/^[a-zA-Z0-9_.-]+\/[a-zA-Z0-9_.-]+$/.test(val)) {
      setNewRepoErr('Use owner/repo format (for example: my-org/my-project).');
      return;
    }
    const err = await onAddManualRepo(val);
    if (err) {
      setNewRepoErr(err);
    } else {
      setNewRepoInput('');
      setNewRepoErr('');
      setAddOpen(false);
    }
  };

  const filteredGhRepos = useMemo(() => {
    const list = ghAccount?.repos || [];
    return list.filter((r) => {
      if (ghFilter === 'selected' && !r.opted_in) return false;
      if (ghFilter === 'private' && !r.private) return false;
      if (ghFilter === 'public' && r.private) return false;
      if (ghSearch.trim()) {
        return r.full_name.toLowerCase().includes(ghSearch.toLowerCase());
      }
      return true;
    });
  }, [ghAccount, ghFilter, ghSearch]);

  const activeRepos = reposMeta?.repos || [];

  return (
    <div className="flex-1 overflow-y-auto custom-scroll px-4 sm:px-8 py-8">
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
          <div>
            <h1 className="text-[26px] font-semibold tracking-tight">Repositories</h1>
            <p className={`text-[13.5px] ${th.text2} mt-1`}>
              The AI can <strong>only</strong> touch repositories you check or add below (<code className="font-mono-tech text-[12px]">OPTED_IN_REPOS</code>).
            </p>
          </div>
          <div className="flex items-center gap-2 self-start sm:self-auto">
            <button
              onClick={onLoadGitHubRepos}
              disabled={ghLoading}
              className={`h-9 px-3.5 rounded-full border ${th.border} ${th.elevated} ${th.hover} text-[12.5px] font-medium flex items-center gap-1.5`}
            >
              <RefreshCw size={13} className={ghLoading ? 'animate-spin' : ''} />
              Refresh GitHub
            </button>
            <button
              onClick={() => setAddOpen((o) => !o)}
              className={`h-9 px-4 rounded-full text-[12.5px] font-medium flex items-center gap-1.5 ${th.accentBg}`}
            >
              <Plus size={14} /> Add Manually
            </button>
          </div>
        </div>

        {/* Manual Add Repo Form */}
        {addOpen && (
          <form onSubmit={handleManualSubmit} className={`rounded-2xl border ${th.border} ${th.elevated} p-4 space-y-2.5`}>
            <div className="text-[12.5px] font-medium">Add a repository by slug</div>
            <div className="flex flex-col sm:flex-row gap-2">
              <input
                type="text"
                value={newRepoInput}
                onChange={(e) => {
                  setNewRepoInput(e.target.value);
                  setNewRepoErr('');
                }}
                placeholder="owner/repo (e.g. octocat/hello-world)"
                className={`flex-1 h-9 px-3 rounded-xl border ${th.border} ${th.canvas} font-mono-tech text-[12.5px] focus:outline-none`}
              />
              <button type="submit" className={`h-9 px-4 rounded-xl text-[12.5px] font-medium ${th.accentBg}`}>
                Add to Allowlist
              </button>
            </div>
            {newRepoErr && <p className="text-[12px] text-rose-400">{newRepoErr}</p>}
          </form>
        )}

        {/* Active Allowlist */}
        <section className="space-y-2.5">
          <h2 className={`text-[12px] font-semibold uppercase tracking-wider ${th.text3}`}>
            Allowed Repositories ({activeRepos.length})
          </h2>
          <div className={`rounded-2xl border ${th.border} ${th.elevated} divide-y ${th.divide} overflow-hidden`}>
            {activeRepos.length === 0 ? (
              <div className={`p-8 text-center text-[13.5px] ${th.text2}`}>
                No repositories opted in yet. Check any repository from your GitHub account below or click <strong>Add Manually</strong>.
              </div>
            ) : (
              activeRepos.map((r) => (
                <div key={r.id} className="p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono-tech text-[14px] font-medium">{r.name}</span>
                      <span className={`px-2 py-0.5 rounded-md text-[11px] bg-white/[0.06] ${th.text3}`}>
                        Queue #{r.rotation_index}
                      </span>
                    </div>
                    <div className={`flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] ${th.text3}`}>
                      <span>{r.latest_run ? `Last: ${r.latest_run.outcome_detail}` : 'No runs yet'}</span>
                      <span>·</span>
                      {r.lock?.locked ? (
                        <span className="text-amber-300 inline-flex items-center gap-1">
                          <Lock size={11} /> Locked ({r.lock.ttl_display})
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1">
                          <Unlock size={11} /> Unlocked
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <button
                      onClick={() => onTogglePause(r)}
                      className={`h-8 px-3 rounded-full border text-[12px] font-medium ${
                        !r.paused
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25'
                          : `${th.border} ${th.text3}`
                      }`}
                    >
                      {r.paused ? 'Paused' : 'Active'}
                    </button>
                    <button
                      onClick={() => onToggleLock(r)}
                      className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px] ${th.text2}`}
                    >
                      {r.lock?.locked ? 'Release Lock' : 'Test Lock'}
                    </button>
                    <button
                      onClick={() => onSelectAndRun(r.name)}
                      className={`h-8 px-3.5 rounded-full text-[12px] font-medium ${th.accentBg}`}
                    >
                      Select & Run →
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
          {reposMeta?.lock_warning && (
            <p className={`text-[12px] ${th.text3}`}>{reposMeta.lock_warning}</p>
          )}
        </section>

        {/* GitHub Account Picker */}
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className={`text-[12px] font-semibold uppercase tracking-wider ${th.text3}`}>
                Pick from Your GitHub Account
              </h2>
              {ghAccount?.connected && (
                <p className={`text-[12px] ${th.text3} mt-0.5`}>
                  Signed in as <span className="font-mono-tech">{ghAccount.login}</span> · Scopes:{' '}
                  {(ghAccount.scopes || []).join(', ') || 'fine-grained'}
                </p>
              )}
            </div>
          </div>

          {!ghAccount?.connected ? (
            <div className={`rounded-2xl border ${th.border} ${th.elevated} p-5 text-[13px] ${th.text2} flex items-center justify-between gap-3`}>
              <span className="flex items-center gap-2">
                <FolderGit2 size={16} className={th.text3} />
                {ghAccount?.error || 'Connect your GitHub Token in Safety & Settings -> Keys to browse and 1-click check your repositories.'}
              </span>
            </div>
          ) : (
            <div className={`rounded-2xl border ${th.border} ${th.elevated} overflow-hidden`}>
              <div className={`p-3.5 border-b ${th.border} flex flex-col sm:flex-row sm:items-center justify-between gap-2.5`}>
                <div className="relative flex-1 max-w-xs">
                  <Search size={13} className={`absolute left-3 top-2.5 ${th.text3}`} />
                  <input
                    type="text"
                    value={ghSearch}
                    onChange={(e) => setGhSearch(e.target.value)}
                    placeholder="Filter GitHub repos..."
                    className={`w-full h-8 pl-8 pr-3 rounded-lg border ${th.border} ${th.canvas} text-[12.5px] focus:outline-none`}
                  />
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {[
                    { id: 'all', label: 'All' },
                    { id: 'selected', label: 'Selected' },
                    { id: 'private', label: 'Private' },
                    { id: 'public', label: 'Public' },
                  ].map((f) => (
                    <button
                      key={f.id}
                      onClick={() => setGhFilter(f.id)}
                      className={`h-7 px-2.5 rounded-full text-[11.5px] border ${
                        ghFilter === f.id ? th.accentSoft : `${th.border} ${th.text3}`
                      }`}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className={`max-h-[360px] overflow-y-auto divide-y ${th.divide} custom-scroll`}>
                {filteredGhRepos.map((repo) => (
                  <button
                    key={repo.full_name}
                    onClick={() => onToggleOptIn(repo.full_name, repo.opted_in)}
                    className={`w-full text-left px-4 py-3 ${th.hover} flex items-center justify-between gap-3 transition-colors`}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      {repo.opted_in ? (
                        <CheckSquare size={16} className={`${th.accentText} shrink-0`} />
                      ) : (
                        <Square size={16} className={`${th.text3} shrink-0`} />
                      )}
                      <div className="min-w-0">
                        <div className="font-mono-tech text-[13px] font-medium truncate">
                          {repo.full_name}
                        </div>
                        <div className={`text-[11.5px] ${th.text3} flex items-center gap-2`}>
                          <span>{repo.private ? 'Private' : 'Public'}</span>
                          {repo.language && <span>· {repo.language}</span>}
                          <span>· {repo.default_branch}</span>
                        </div>
                      </div>
                    </div>
                    <span className={`text-[11.5px] font-medium shrink-0 ${repo.opted_in ? 'text-emerald-300' : th.text3}`}>
                      {repo.opted_in ? 'Opted In' : 'Click to Add'}
                    </span>
                  </button>
                ))}
                {filteredGhRepos.length === 0 && (
                  <div className={`p-6 text-center text-[12.5px] ${th.text3}`}>
                    No repositories match your filter.
                  </div>
                )}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

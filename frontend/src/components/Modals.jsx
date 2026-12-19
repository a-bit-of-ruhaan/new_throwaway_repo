import React from 'react';
import { Command, Copy, Download, Lock, Search, Terminal, X } from 'lucide-react';
import { downloadTextFile } from '../utils/uiHelpers';

export function AuthUnlockOverlay({ th, tokenDraft, setTokenDraft, onUnlock }) {
  return (
    <div className={`mx-4 sm:mx-6 mt-4 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3`}>
      <div className="flex items-start gap-2.5 text-[13px] text-amber-200">
        <Lock size={16} className="text-amber-400 shrink-0 mt-0.5" />
        <div>
          <div className="font-semibold">Control Plane Token Required</div>
          <div className="text-[12px] opacity-85">
            Enter your <code className="font-mono-tech">CONTROL_PLANE_TOKEN</code> to unlock API actions.
          </div>
        </div>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onUnlock();
        }}
        className="flex items-center gap-2"
      >
        <input
          type="password"
          value={tokenDraft}
          onChange={(e) => setTokenDraft(e.target.value)}
          placeholder="Paste X-Control-Token"
          className={`h-9 px-3 rounded-xl border ${th.border} ${th.canvas} font-mono-tech text-[12px] focus:outline-none`}
        />
        <button type="submit" className={`h-9 px-4 rounded-xl text-[12px] font-semibold ${th.accentBg}`}>
          Unlock
        </button>
      </form>
    </div>
  );
}

export function DangerConfirmModal({ th, modal, confirmText, setConfirmText, onClose, onConfirm }) {
  if (!modal) return null;
  return (
    <div onClick={onClose} className="fixed inset-0 z-50 bg-black/65 flex items-center justify-center p-4">
      <div
        onClick={(e) => e.stopPropagation()}
        className={`w-full max-w-md rounded-2xl border ${th.border} ${th.elevated} p-5 space-y-4 shadow-2xl`}
      >
        <h3 className="text-[16px] font-semibold">{modal.title}</h3>
        <p className={`text-[13px] ${th.text2}`}>{modal.body}</p>
        <p className={`text-[12.5px] ${th.text2}`}>
          Type <code className="font-mono-tech text-rose-300">{modal.phrase}</code> below to confirm:
        </p>
        <input
          type="text"
          value={confirmText}
          onChange={(e) => setConfirmText(e.target.value)}
          placeholder={modal.phrase}
          className={`w-full h-9 px-3 rounded-xl border ${th.border} ${th.canvas} font-mono-tech text-[12.5px] focus:outline-none`}
        />
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className={`h-8 px-3.5 rounded-full border ${th.border} text-[12px]`}>
            Cancel
          </button>
          <button
            disabled={confirmText !== modal.phrase}
            onClick={onConfirm}
            className="h-8 px-4 rounded-full bg-rose-500 text-white text-[12px] font-medium disabled:opacity-40"
          >
            Confirm Enable
          </button>
        </div>
      </div>
    </div>
  );
}

export function ExportPreviewModal({ th, modal, onClose, showToast }) {
  if (!modal) return null;
  return (
    <div onClick={onClose} className="fixed inset-0 z-50 bg-black/65 flex items-center justify-center p-4">
      <div
        onClick={(e) => e.stopPropagation()}
        className={`w-full max-w-2xl max-h-[85vh] rounded-2xl border ${th.border} ${th.elevated} flex flex-col overflow-hidden shadow-2xl`}
      >
        <div className={`px-5 py-3.5 border-b ${th.border} flex items-center justify-between gap-2`}>
          <h3 className="text-[14.5px] font-semibold font-mono-tech truncate">{modal.title}</h3>
          <button onClick={onClose} className={`p-1.5 rounded-lg ${th.text2} ${th.hover}`}>
            <X size={16} />
          </button>
        </div>
        <pre className={`flex-1 overflow-auto p-4 font-mono-tech text-[12px] ${th.canvas} ${th.text2} custom-scroll`}>
          {modal.content}
        </pre>
        <div className={`px-5 py-3 border-t ${th.border} flex justify-end gap-2`}>
          <button
            onClick={() => {
              navigator.clipboard?.writeText(modal.content).catch(() => {});
              showToast('Copied to clipboard');
            }}
            className={`h-8 px-3.5 rounded-full border ${th.border} ${th.hover} text-[12px] flex items-center gap-1.5`}
          >
            <Copy size={12} /> Copy
          </button>
          <button
            onClick={() => {
              downloadTextFile(modal.filename, modal.content);
              showToast(`Downloaded ${modal.filename}`);
            }}
            className={`h-8 px-4 rounded-full text-[12px] font-medium flex items-center gap-1.5 ${th.accentBg}`}
          >
            <Download size={12} /> Download
          </button>
        </div>
      </div>
    </div>
  );
}

export function CommandPaletteModal({ th, open, query, setQuery, items, onClose }) {
  if (!open) return null;
  const filtered = items.filter((it) =>
    `${it.group} ${it.label}`.toLowerCase().includes(query.toLowerCase())
  );
  return (
    <div onClick={onClose} className="fixed inset-0 z-50 bg-black/65 flex items-start justify-center pt-20 p-4">
      <div
        onClick={(e) => e.stopPropagation()}
        className={`w-full max-w-lg rounded-2xl border ${th.border} ${th.elevated} overflow-hidden shadow-2xl`}
      >
        <div className={`px-4 py-3 border-b ${th.border} flex items-center gap-2.5`}>
          <Search size={15} className={th.text3} />
          <input
            autoFocus
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to page or run quick action..."
            className="flex-1 bg-transparent text-[13.5px] focus:outline-none"
          />
          <span className={`font-mono-tech text-[11px] ${th.text3} flex items-center gap-1`}>
            <Command size={11} /> K
          </span>
        </div>
        <div className="max-h-72 overflow-y-auto p-1.5 custom-scroll">
          {filtered.map((it) => (
            <button
              key={it.id}
              onClick={() => {
                it.action();
                onClose();
              }}
              className={`w-full text-left px-3 py-2 rounded-xl ${th.hover} flex items-center justify-between text-[13px]`}
            >
              <span>{it.label}</span>
              <span className={`font-mono-tech text-[10.5px] ${th.text3}`}>{it.group}</span>
            </button>
          ))}
          {filtered.length === 0 && (
            <div className={`p-6 text-center text-[12.5px] ${th.text3}`}>No matching commands.</div>
          )}
        </div>
      </div>
    </div>
  );
}

export function LiveConsoleDrawer({ th, open, onClose, logs, filter, setFilter }) {
  if (!open) return null;
  const visible = logs.filter((l) => filter === 'ALL' || l.level === filter);
  return (
    <div className={`h-56 shrink-0 border-t ${th.border} ${th.sidebar} flex flex-col`}>
      <div className={`h-9 px-4 border-b ${th.border} flex items-center justify-between gap-2 text-[12px]`}>
        <span className="flex items-center gap-2 font-medium">
          <Terminal size={13} className={th.accentText} /> Live Backend Console ({visible.length})
        </span>
        <div className="flex items-center gap-1.5">
          {['ALL', 'INFO', 'WARN', 'ERROR'].map((lv) => (
            <button
              key={lv}
              onClick={() => setFilter(lv)}
              className={`px-2 py-0.5 rounded text-[10.5px] font-mono-tech ${
                filter === lv ? th.accentSoft : th.text3
              }`}
            >
              {lv}
            </button>
          ))}
          <button onClick={onClose} className={`p-1 rounded ${th.text2} ${th.hover}`}>
            <X size={13} />
          </button>
        </div>
      </div>
      <div className="flex-1 overflow-y-auto px-4 py-2 font-mono-tech text-[11.5px] space-y-1 custom-scroll">
        {visible.length === 0 ? (
          <div className={th.text3}>No log entries yet.</div>
        ) : (
          visible.slice(-150).map((entry) => {
            const lvlColor =
              entry.level === 'ERROR'
                ? 'text-rose-400'
                : entry.level === 'WARN'
                ? 'text-amber-300'
                : 'text-emerald-300';
            return (
              <div key={entry.id} className="flex gap-2.5 leading-snug">
                <span className={`${th.text3} shrink-0`}>{entry.ts}</span>
                <span className={`${lvlColor} w-11 shrink-0`}>{entry.level}</span>
                <span className={`${th.text3} shrink-0`}>{entry.mod}</span>
                <span className={th.text2}>{entry.msg}</span>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

import { useState } from "react";
import { useGT } from "gt-react";
import { scopeThreadRef } from "@t3tools/client-runtime/environment";
import type { EnvironmentId, ThreadId, ProjectId } from "@t3tools/contracts";
import { useThreadActions } from "../hooks/useThreadActions";
import { useArchivedThreadSnapshots } from "../lib/archivedThreadsState";
import { useEnvironments } from "../state/environments";
import { orchestrationEnvironment } from "../state/orchestration";
import { useEnvironmentQuery } from "../state/query";
import { useDebouncedValue } from "../state/queries";
import { Button } from "./ui/button";

type ArchiveProps = {
  query: string;
  close: () => void;
  scope?: Readonly<Record<string, ReadonlyArray<ProjectId>>> | undefined;
};
export function ArchiveSearch({ query, close, scope }: ArchiveProps) {
  const gt = useGT();
  const [include, setInclude] = useState(false);
  const term = useDebouncedValue(query.trim().slice(0, 200), 350);
  return (
    <section className="shrink-0 border-b border-border px-3 py-1.5 text-xs">
      <label className="inline-flex cursor-pointer items-center gap-2 text-muted-foreground">
        <input
          type="checkbox"
          checked={include}
          onChange={(event) => setInclude(event.target.checked)}
        />
        {gt`Include archived threads`}
      </label>
      {include && term.length >= 2 && term === query.trim().slice(0, 200) ? (
        <ArchiveResults
          scope={scope}
          key={JSON.stringify([term, scope])}
          query={term}
          close={close}
        />
      ) : null}
    </section>
  );
}

function ArchiveResults({ query, close, scope }: ArchiveProps) {
  const { environments } = useEnvironments();
  const ids = environments
    .filter((e) => e.connection.phase === "connected" && (!scope || scope[e.environmentId]?.length))
    .map((e) => e.environmentId);
  const { snapshots, error } = useArchivedThreadSnapshots(ids);
  const [selected, setSelected] = useState<{
    environmentId: EnvironmentId;
    threadId: ThreadId;
  } | null>(null);
  return (
    <div className="max-h-56 overflow-y-auto">
      {error && <div role="alert">{error}</div>}
      {snapshots.map(({ environmentId, snapshot }) => {
        if (selected && selected.environmentId !== environmentId) return null;
        const titles = new Map(snapshot.threads.map((t) => [t.id, t.title]));
        const threadId = selected?.threadId;
        if (threadId && !titles.has(threadId)) return null;
        return (
          <ArchivePage
            key={JSON.stringify([environmentId, threadId])}
            environmentId={environmentId}
            query={query}
            projectIds={scope?.[environmentId]}
            titles={titles}
            threadId={threadId}
            select={(id) => setSelected(id ? { environmentId, threadId: id } : null)}
            close={close}
          />
        );
      })}
    </div>
  );
}

function ArchivePage({
  query,
  environmentId,
  projectIds,
  threadId,
  titles,
  select,
  close,
}: {
  query: string;
  environmentId: EnvironmentId;
  projectIds: ReadonlyArray<ProjectId> | undefined;
  threadId: ThreadId | undefined;
  titles: ReadonlyMap<ThreadId, string>;
  select: (id: ThreadId | null) => void;
  close: () => void;
}) {
  const gt = useGT();
  const [offset, setOffset] = useState(0);
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const { unarchiveThread } = useThreadActions();
  const result = useEnvironmentQuery(
    orchestrationEnvironment.threadSearch({
      environmentId,
      input: {
        query,
        ...(projectIds ? { projectIds } : {}),
        archivePage: { offset, ...(threadId ? { threadId } : {}) },
      },
    }),
  );
  const rows = result.data?.archiveRows;
  const restore = async (id: ThreadId) => {
    setSaving(true);
    const answer = await unarchiveThread(scopeThreadRef(environmentId, id), { navigate: true });
    setSaving(false);
    if (answer._tag === "Failure") setFailed(true);
    else close();
  };
  return (
    <div className="space-y-1 py-1">
      {threadId && (
        <div className="sticky top-0 flex items-center gap-2 bg-popover py-1">
          <Button size="sm" variant="outline" onClick={() => select(null)}>{gt`Back`}</Button>
          <strong className="min-w-0 flex-1 truncate">{titles.get(threadId)}</strong>
          <Button
            size="sm"
            disabled={saving}
            onClick={() => void restore(threadId)}
          >{gt`Restore and continue`}</Button>
        </div>
      )}
      {failed && <div role="alert">{gt`Failed to unarchive thread`}</div>}
      {result.error && <div role="alert">{result.error}</div>}
      {result.isPending && <div role="status">{gt`Searching messages…`}</div>}
      {rows?.length === 0 && <div className="text-muted-foreground">{gt`No results`}</div>}
      {rows?.slice(0, 20).map((row) =>
        threadId ? (
          <article
            key={row.rowKey}
            className="border-b border-border py-2 whitespace-pre-wrap break-words"
          >
            <strong>{row.role === "user" ? gt`You` : gt`Assistant`}</strong>
            <p>{row.body}</p>
          </article>
        ) : titles.has(row.threadId) ? (
          <button
            key={row.threadId}
            type="button"
            className="block w-full truncate rounded px-2 py-1 text-left hover:bg-accent"
            onClick={() => select(row.threadId)}
          >
            <span className="text-muted-foreground">{gt`Archived`} · </span>
            {row.title}
          </button>
        ) : null,
      )}
      {offset > 0 && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setOffset(offset - 20)}
        >{gt`Previous`}</Button>
      )}
      {rows && rows.length > 20 && (
        <Button variant="ghost" size="sm" onClick={() => setOffset(offset + 20)}>{gt`Next`}</Button>
      )}
    </div>
  );
}

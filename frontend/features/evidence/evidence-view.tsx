"use client";
/* eslint-disable @next/next/no-img-element -- Private authenticated bytes use temporary blob URLs, without an image proxy. */

import { useEffect, useRef, useState } from "react";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Dialog } from "../../components/ui/dialog";
import { EmptyState } from "../../components/ui/empty-state";
import { Field, Input } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { imageKey } from "./controller";
import type { EvidenceFile, EvidenceVariant } from "./contracts";
import { useEvidence } from "./provider";

function EvidenceImage({ file, variant = "thumbnail", eager = false }: { file: EvidenceFile; variant?: EvidenceVariant; eager?: boolean }) {
  const { state, loadImage, releaseImage } = useEvidence();
  const ref = useRef<HTMLDivElement>(null);
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const image = state.images[imageKey(file.id, variant)];
  useEffect(() => {
    if (file.state !== "processed") return;
    const release = () => releaseImage(file.id, variant);
    if (eager || typeof IntersectionObserver === "undefined") { void loadImage(file, variant); return release; }
    let observing = true;
    const observer = new IntersectionObserver((entries) => {
      if (!observing) return;
      if (entries.some((entry) => entry.isIntersecting)) void loadImage(file, variant);
      else release();
    });
    if (ref.current) observer.observe(ref.current);
    return () => { observing = false; observer.disconnect(); release(); };
  }, [file, variant, eager, loadImage, releaseImage]);
  return <div ref={ref} className={`evidence-image evidence-image-${variant}`}>
    {file.state === "document" ? <span>PDF document</span> : file.state !== "processed" || image?.tag === "failed" || (image?.tag === "ready" && image.url === failedUrl) ? <span>Preview unavailable</span> :
      image?.tag === "ready" ? <img src={image.url} alt={variant === "archival" ? `Evidence file ${file.file_order + 1}` : ""} loading={eager ? "eager" : "lazy"} onError={() => setFailedUrl(image.url)} /> : <span role="status">Loading preview…</span>}
  </div>;
}
function DateLabel({ value }: { value: string }) {
  const { state } = useEvidence();
  return <time dateTime={value}>{new Intl.DateTimeFormat(undefined, { timeZone: state.timezone, dateStyle: "medium" }).format(new Date(value))}</time>;
}
function UploadCard() {
  const { state, upload } = useEvidence();
  const pending = state.upload.tag === "pending";
  if (state.readOnly) return null;
  return <Card className="evidence-upload">
    <Field label="Add evidence" hint="JPEG, PNG, WEBP or PDF · Up to 20 files">
      <Input type="file" accept="image/jpeg,image/png,image/webp,application/pdf" multiple capture="environment" disabled={pending} onChange={(event) => {
        const files = Array.from(event.currentTarget.files ?? []); event.currentTarget.value = "";
        if (files.length) void upload(files);
      }} />
    </Field>
    {pending && <div className="evidence-progress" role="status"><progress aria-label="Uploading and preparing evidence" /><span>Uploading and preparing evidence… This may take a few minutes.</span></div>}
    {state.upload.error && <InlineNotice tone={state.upload.tag === "uncertain" ? "warn" : "error"}>{state.upload.error}</InlineNotice>}
    {state.upload.tag === "succeeded" && <InlineNotice>Evidence uploaded.</InlineNotice>}
  </Card>;
}
function ImageViewer() {
  const { state, select } = useEvidence();
  if (state.bundle.tag !== "ready" || state.selected === null) return null;
  const { files } = state.bundle.data;
  const index = state.selected;
  return <Dialog open title="Evidence image" onClose={() => select(null)} onKeyDown={(event) => {
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault(); const next = index + (event.key === "ArrowLeft" ? -1 : 1);
        if (next >= 0 && next < files.length) select(next);
      }
    }}>
    <div className="evidence-viewer">
      <EvidenceImage key={files[index].id} file={files[index]} variant="archival" eager />
      <div className="evidence-viewer-controls">
        <Button aria-disabled={index === 0} onClick={() => { if (index > 0) select(index - 1); }}>Previous image</Button>
        <span role="status">File {index + 1} of {files.length}</span>
        <Button aria-disabled={index === files.length - 1} onClick={() => { if (index < files.length - 1) select(index + 1); }}>Next image</Button>
      </div>
    </div>
  </Dialog>;
}
export function EvidenceView() {
  const { state, refresh, openBundle, closeBundle, select } = useEvidence();
  if (state.tag !== "ready") return <p role="status">Select an available ledger to view evidence.</p>;
  const showingBundle = state.bundle.tag !== "idle";
  return <div className="evidence-workspace">
    <div className="section-heading"><h1>Evidence</h1><Button variant="quiet" disabled={state.upload.tag === "pending" || state.list.tag === "loading" || state.more} onClick={() => { void refresh(); }}>Refresh evidence</Button></div>
    <UploadCard />
    {state.error && <InlineNotice tone="error">{state.error}</InlineNotice>}
    {showingBundle ? <section aria-label="Evidence bundle" className="evidence-section">
      <Button variant="quiet" onClick={closeBundle}>Back to evidence</Button>
      {state.bundle.tag === "loading" && <p role="status">Loading files…</p>}
      {state.bundle.tag === "failed" && <InlineNotice tone="error">{state.bundle.error}</InlineNotice>}
      {state.bundle.tag === "ready" && <>
        <div className="section-heading"><h2>{state.bundle.data.title || "Evidence bundle"}</h2><DateLabel value={state.bundle.data.created_at} /></div>
        {state.bundle.data.files.length === 0 ? <p>No files in this bundle.</p> : <ol className="evidence-grid" aria-label="Evidence files">{state.bundle.data.files.map((file, index) => <li key={file.id}>
          <Card><button className="evidence-tile" aria-label={`Open file ${index + 1}`} onClick={() => select(index)}><EvidenceImage file={file} /><span className="evidence-tile-meta">File {index + 1}</span></button></Card>
        </li>)}</ol>}
        {state.bundle.data.next_file_order !== null && <Button disabled={state.more} onClick={() => { if (state.bundle.tag === "ready") void openBundle(state.bundle.data.id, true); }}>{state.more ? "Loading…" : "Load more files"}</Button>}
      </>}
    </section> : <section className="evidence-section" aria-label="Evidence library">
      {state.list.tag === "loading" && <p role="status">Loading evidence…</p>}
      {state.list.tag === "failed" && <InlineNotice tone="error">{state.list.error} <Button onClick={() => { void refresh(); }}>Retry</Button></InlineNotice>}
      {state.list.tag === "ready" && (state.list.data.items.length === 0 ? <EmptyState action={null}>No evidence yet</EmptyState> : <>
        <ul className="evidence-grid" aria-label="Evidence bundles">{state.list.data.items.map((bundle) => <li key={bundle.id}><Card>
          <button className="evidence-tile" aria-label={`Open ${bundle.title || "evidence bundle"}`} onClick={() => { void openBundle(bundle.id); }}>
            {bundle.first_file ? <EvidenceImage file={bundle.first_file} /> : <div className="evidence-image">No files</div>}
            <span className="evidence-tile-meta"><strong>{bundle.title || "Evidence bundle"}</strong><span>{bundle.file_count} {bundle.file_count === 1 ? "file" : "files"} · <DateLabel value={bundle.created_at} /></span></span>
          </button>
        </Card></li>)}</ul>
        {state.list.data.next_cursor && <Button disabled={state.more} onClick={() => { void refresh(true); }}>{state.more ? "Loading…" : "Load more evidence"}</Button>}
      </>)}
    </section>}
    <ImageViewer />
  </div>;
}

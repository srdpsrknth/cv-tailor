import type { AnswerSheet, ApplicationDetail, Claim, RevisionContent, RevisionEntry } from '../api/generated';
import { ApiError } from '../api/http';
import type { EditApi } from '../api/edit';
import type { WorkspaceApi } from '../api/types';
import { EditSession } from './edits.svelte';
import { anchorFor, buildSheet, type Block, type RevisionInsert } from './cvsheet';
import { readFit, type Fit } from './sheetfit';
import { nextNumber, shownRevision, versionName, type VersionChoice } from './revisions';
import {
  announcement,
  editsFor,
  focusAfter,
  initialCard,
  limitsOf,
  planView,
  reduce,
  type CardEvent,
  type CardState,
  type FocusTarget,
} from './suggestions';

export interface FocusRequest {
  number: number;
  target: Exclude<FocusTarget, null>;
  /** Changes on every request, so the same target twice still moves focus. */
  seq: number;
}

const messageOf = (error: unknown): string =>
  error instanceof ApiError || error instanceof Error ? error.message : 'Something went wrong. Nothing was changed.';

/**
 * One application's workspace: its saved documents, the suggestion review and the
 * revisions approved in this session. Screens are keyed on the candidate epoch, so a
 * candidate switch discards this store with everything in it (ADR 0022).
 */
export class WorkspaceStore {
  loading = $state(true);
  loadError = $state<string | null>(null);
  detail = $state<ApplicationDetail | null>(null);
  claims = $state<Claim[]>([]);
  cards = $state<CardState[]>([]);
  answers = $state<AnswerSheet | null>(null);
  revisions = $state<{ id: string; claim: number; pages: number | null }[]>([]);
  /** Wording approved into CV revisions in this session, drawn into the sheet. */
  inserts = $state<RevisionInsert[]>([]);
  /** Every saved revision (claim and edit), newest first, as the server numbers them. */
  timeline = $state<RevisionEntry[]>([]);
  /** Which version the workspace shows: the newest revision until the person picks another or the original. */
  choice = $state<VersionChoice>('auto');
  /** Saved text of the revisions fetched so far, by id. */
  revisionData = $state<Record<string, RevisionContent>>({});
  revisionError = $state<string | null>(null);
  /**
   * An older version (or `'original'`) the next revision is built on, after "Start a revision from
   * this version". null means the latest version, which is the default.
   */
  branchFrom = $state<string | null>(null);
  /** An action that would drop unsaved edits, waiting for the person to confirm it. */
  pending = $state<{ kind: 'start' | 'restore' | 'latest'; version: string } | null>(null);
  /** The version being restored, while the server copies it. */
  restoring = $state<string | null>(null);
  /** What the last restore or "Open the Revisions folder" did, for the person to read. */
  notice = $state<{ kind: 'ok' | 'error'; text: string } | null>(null);
  /** The polite announcement; `liveSeq` makes a repeated message speak again. */
  live = $state('');
  liveSeq = $state(0);
  focus = $state<FocusRequest | null>(null);

  constructor(
    readonly api: WorkspaceApi & EditApi,
    readonly profileId: string,
    readonly jobId: string,
  ) {
    this.edit = new EditSession(api, profileId, jobId, () => this.viewContent, (message) => this.say(message),
      () => this.afterSave(), () => this.branchFrom, (id) => this.timeline.find((r) => r.id === id)?.number ?? null);
  }

  /** Manual edits, re-rendering and saved versions (WP7). */
  readonly edit: EditSession;

  fit: Fit | null = $derived(this.detail ? readFit(this.detail) : null);

  /** The revision on show, or null for the original draft. */
  shownEntry: RevisionEntry | null = $derived(shownRevision(this.timeline, this.choice));
  /** The shown revision's saved text, once it has arrived. */
  shownData: RevisionContent | null = $derived(this.shownEntry ? this.revisionData[this.shownEntry.id] ?? null : null);
  /** A revision's text is on show (not the original draft's). */
  showingRevision: boolean = $derived(this.shownData !== null);
  /** The version the next save is built on: the one chosen with "Start a revision", else the latest. null is the original draft. */
  baseId: string | null = $derived(this.branchFrom === 'original' ? null : this.branchFrom ?? this.timeline[0]?.id ?? null);
  /**
   * The version on show is the one a save would build on, so its wording can be edited. Any other
   * version is read-only until a revision is started from it. With no saved revision this is the
   * original draft, as it always was.
   */
  editable: boolean = $derived(
    this.canRerender && (this.shownEntry?.id ?? null) === this.baseId && (this.shownEntry === null || this.shownData !== null),
  );
  /** The newest version, which an edit builds on unless another is chosen. */
  get latest(): RevisionEntry | null {
    return this.timeline[0] ?? null;
  }
  /** The saved CV and letter the documents show: the shown revision's, else the original's. */
  viewContent: unknown = $derived(this.shownData?.content ?? this.detail?.content);
  viewSnapshot: unknown = $derived(this.shownData?.snapshot ?? this.detail?.snapshot);

  blocks: Block[] = $derived.by(() => {
    const detail = this.detail;
    if (!detail) return [];
    const pdf = this.fit?.pdf;
    const quality = (pdf ? (detail.document_quality as Record<string, { layout?: { section_order?: string[] } }>)?.[pdf] : undefined) ?? undefined;
    // A revision's text already holds its approved wording and edits, so nothing is drawn over it.
    const revised = this.shownData;
    // Wording approved in this session stays highlighted where it appears in the revision.
    if (revised) {
      const sheet = buildSheet(revised.content, revised.snapshot, [], quality?.layout?.section_order, this.editable ? this.edit.edits : {});
      return sheet.map((b) => {
        const mine = b.kind === 'bullet' ? this.inserts.find((i) => i.text === b.text) : undefined;
        return mine ? { ...b, claim: mine.claim } : b;
      });
    }
    return buildSheet(detail.content, detail.snapshot, this.inserts, quality?.layout?.section_order, this.editable ? this.edit.edits : {});
  });

  /** An answers-only application has no CV or letter to re-render (WP9), so it has no edit session. */
  get canRerender(): boolean {
    // A CV-only application is re-rendered once its letter exists (services.cover_letter_draft).
    return !!this.detail && this.detail.status !== 'Answers only' && this.detail.status !== 'CV only';
  }

  async load(): Promise<void> {
    this.loading = true;
    this.loadError = null;
    try {
      const [detail, claims, revisions] = await Promise.all([
        this.api.getApplication(this.profileId, this.jobId),
        this.api.getClaims(this.profileId, this.jobId),
        this.api.claimRevisions(this.profileId, this.jobId).catch(() => ({ formats: [], revisions: [] })),
      ]);
      this.detail = detail;
      this.claims = claims;
      this.revisions = revisions.revisions.map((r) => ({
        id: String(r.id),
        claim: Number(r.claim),
        pages: typeof r.pages === 'number' ? r.pages : null,
      }));
      this.cards = claims.map((claim) => initialCard(claim, this.revisions.find((r) => r.claim === claim.number)?.id ?? null));
      // Know the newest revision before the sheet draws, so it never flashes the original draft first.
      await this.refreshTimeline();
      this.adoptDensity();
      if (this.canRerender) void this.edit.load();
      void this.api.getAnswers(this.profileId, this.jobId).then(
        (sheet) => { this.answers = sheet; },
        () => { this.answers = null; },
      );
    } catch (error) {
      this.loadError = messageOf(error);
    } finally {
      this.loading = false;
    }
  }

  /** Read the revision list again (a revision was just saved) and fetch the text of the one to show. */
  async refreshTimeline(): Promise<void> {
    try {
      this.timeline = (await this.api.revisionTimeline(this.profileId, this.jobId)).revisions;
    } catch {
      // An older or unreachable server: the workspace keeps its original-draft view and version lists.
      this.timeline = [];
    }
    await this.ensureContent();
  }

  /** Fetch the saved text of the shown revision. A failure is shown, and the original draft stays on screen. */
  async ensureContent(): Promise<void> {
    const entry = this.shownEntry;
    this.revisionError = null;
    if (!entry || this.revisionData[entry.id]) return;
    try {
      const data = await this.api.revisionContent(this.profileId, this.jobId, entry.id);
      this.revisionData = { ...this.revisionData, [entry.id]: data };
    } catch (error) {
      this.revisionError = `Version ${entry.number} could not be opened: ${messageOf(error)}`;
    }
  }

  /** Show a revision by id, or `'original'`. */
  select(choice: VersionChoice): void {
    this.choice = choice;
    void this.ensureContent();
  }

  /** The density the base version was rendered with is where the next render starts, so a render never loses it by accident. */
  private adoptDensity(): void {
    const density = this.timeline.find((r) => r.id === this.baseId)?.layout_preset;
    this.edit.preset = density || 'auto';
    this.edit.rebase();
  }

  /** A version was saved (an edit re-rendered): show the new latest, with the edits now inside it. */
  private async afterSave(): Promise<void> {
    this.branchFrom = null;
    this.pending = null;
    this.choice = 'auto';
    await this.refreshTimeline();
    // The mock keeps no versions; there the edits stay on the sheet, as they always did.
    if (this.timeline.length > 0) this.edit.rebase();
    await this.edit.refresh();
  }

  // --- start a revision from any version, go back to the latest, restore -----------------------

  /** Ask for one of the three actions. Unsaved edits would be dropped by it, so the person confirms first. */
  request(kind: 'start' | 'restore' | 'latest', version: string): void {
    if (this.edit.count > 0 || (kind !== 'restore' && this.edit.active)) {
      this.pending = { kind, version };
      this.say(`You have ${this.edit.count} unsaved ${this.edit.count === 1 ? 'edit' : 'edits'}. Confirm to discard ${this.edit.count === 1 ? 'it' : 'them'}, or keep editing.`);
      return;
    }
    void this.run(kind, version);
  }

  confirmPending(): void {
    const action = this.pending;
    this.pending = null;
    if (action) void this.run(action.kind, action.version);
  }

  cancelPending(): void {
    this.pending = null;
    this.say('Kept your edits.');
  }

  private run(kind: 'start' | 'restore' | 'latest', version: string): Promise<void> {
    if (kind === 'restore') return this.restore(version);
    if (kind === 'latest') return this.backToLatest();
    return this.startFrom(version);
  }

  /** "Start a revision from this version": show that version, editable. The next save is built on it and becomes the latest. */
  async startFrom(version: string): Promise<void> {
    const entry = this.timeline.find((r) => r.id === version) ?? null;
    if (version !== 'original' && !entry) return;
    this.notice = null;
    // Starting from the latest is just editing the latest.
    this.branchFrom = entry && entry.id === this.latest?.id ? null : version;
    this.choice = version;
    await this.ensureContent();
    this.adoptDensity();
    await this.edit.refresh();
    this.say(version === 'original'
      ? 'Editing the original draft. Saving makes a new version built on it.'
      : `Editing ${versionName(entry!).toLowerCase()}. Saving makes a new version built on it.`);
  }

  /** Leave a branch: show and edit the latest version again. */
  async backToLatest(): Promise<void> {
    this.branchFrom = null;
    this.choice = 'auto';
    this.notice = null;
    await this.ensureContent();
    this.adoptDensity();
    await this.edit.refresh();
    this.say(this.latest ? `Back on ${versionName(this.latest).toLowerCase()}, the latest version.` : 'Back on the original draft.');
  }

  /** Free. Save a copy of an older version as a new latest version. Nothing is changed or deleted. */
  async restore(version: string): Promise<void> {
    if (this.restoring) return;
    this.restoring = version;
    this.notice = null;
    const source = this.timeline.find((r) => r.id === version);
    const was = source ? versionName(source).toLowerCase() : 'the original draft';
    try {
      await this.api.restoreRevision(this.profileId, this.jobId, version);
      this.branchFrom = null;
      this.choice = 'auto';
      await this.refreshTimeline();
      this.adoptDensity();
      await this.edit.refresh();
      const text = `Restored ${was} as version ${this.latest?.number ?? nextNumber(this.timeline)}, now the latest. Nothing was removed.`;
      this.notice = { kind: 'ok', text };
      this.say(text);
    } catch (error) {
      const text = `Not restored. ${messageOf(error)} Nothing was changed.`;
      this.notice = { kind: 'error', text };
      this.say(text);
    } finally {
      this.restoring = null;
    }
  }

  /** Show the Revisions folder in Finder or Explorer. It opens on the computer that runs this app. */
  async openRevisionsFolder(): Promise<void> {
    this.notice = null;
    try {
      await this.api.openRevisionsFolder(this.profileId, this.jobId);
      this.say('Opened the Revisions folder.');
    } catch (error) {
      const text = `The Revisions folder did not open. ${messageOf(error)}`;
      this.notice = { kind: 'error', text };
      this.say(text);
    }
  }

  /** The Word, text or PDF file of a claim revision. */
  claimFileUrl(revision: string, label: string): string {
    return this.api.revisionArtifactUrl(this.profileId, this.jobId, revision, label, false);
  }

  claim(number: number): Claim {
    return this.claims.find((c) => c.number === number)!;
  }

  card(number: number): CardState {
    return this.cards.find((c) => c.number === number)!;
  }

  anchor(number: number): string {
    return anchorFor(this.claim(number).attach_to);
  }

  revisionUrl(revision: string): string {
    return this.api.revisionArtifactUrl(this.profileId, this.jobId, revision, 'PDF', true);
  }

  renderRevisionUrl(revision: string, name: string, inline = false): string {
    return this.api.renderRevisionUrl(this.profileId, this.jobId, revision, name, inline);
  }

  artifactUrl(name: string, inline = false): string {
    return this.api.artifactUrl(this.profileId, this.jobId, name, inline);
  }

  say(message: string): void {
    this.live = message;
    this.liveSeq += 1;
  }

  private requestFocus(number: number, target: FocusTarget): void {
    if (target) this.focus = { number, target, seq: (this.focus?.seq ?? 0) + 1 };
  }

  /** Apply one event to a card, announce it, move focus, then run the server call it starts. */
  dispatch(number: number, event: CardEvent): void {
    const before = this.card(number);
    if (!before) return;
    const after = reduce(before, event, limitsOf(this.claim(number)));
    if (after === before) return;
    this.cards = this.cards.map((c) => (c.number === number ? after : c));
    const message = announcement(before, after);
    if (message) this.say(message);
    // A refused save or approve keeps the phase: focus the field with the problem.
    const target = after.errorField && after.error !== before.error ? { kind: 'field' as const } : focusAfter(before.phase, after.phase);
    this.requestFocus(number, target);
    void this.effect(number, before, after);
  }

  /**
   * Restoring a backup also removes every addition made after it. Read the server's claims again
   * and show those cards as not reviewed, so no card claims a profile entry that is gone.
   */
  private async syncAfterUndo(except: number): Promise<void> {
    try {
      const fresh = await this.api.getClaims(this.profileId, this.jobId);
      const saved = ['inprofile', 'undo-confirm', 'cv-loading', 'cvedit', 'cv-saving', 'incv'];
      const gone = fresh.filter((c) => c.number !== except && c.status === 'pending' && saved.includes(this.card(c.number)?.phase ?? ''));
      if (!gone.length) return;
      this.claims = fresh;
      this.cards = this.cards.map((c) => (gone.some((g) => g.number === c.number) ? initialCard(fresh.find((f) => f.number === c.number)!) : c));
      const names = gone.map((g) => `S${g.number}`).join(', ');
      this.say(`${names} ${gone.length === 1 ? 'was' : 'were'} also removed from your profile: ${gone.length === 1 ? 'it was' : 'they were'} added after that backup.`);
    } catch {
      // The profile is already restored; a reload shows the server's state.
    }
  }

  private async effect(number: number, before: CardState, after: CardState): Promise<void> {
    if (before.phase === after.phase) return;
    const claim = this.claim(number);
    const p = this.profileId;
    const j = this.jobId;
    try {
      switch (after.phase) {
        case 'planning': {
          const result = await this.api.planClaim(p, j, number, editsFor(claim, after)?.[String(number)] ?? null);
          this.dispatch(number, { type: 'plan-ok', plan: planView(result) });
          break;
        }
        case 'accepting': {
          const result = await this.api.acceptClaim(p, j, number, editsFor(claim, after)?.[String(number)] ?? null);
          if (!result.accepted.includes(number)) {
            this.dispatch(number, { type: 'accept-failed', message: result.skipped[0]?.reason ?? 'The profile was not changed.' });
          } else {
            this.claims = this.claims.map((c) => (c.number === number ? { ...c, status: 'accepted', accepted_text: after.wording } : c));
            this.dispatch(number, { type: 'accept-ok', backup: result.backup ?? null });
          }
          break;
        }
        case 'dismissed':
          if (before.phase === 'pending') await this.api.rejectClaim(p, j, number);
          break;
        case 'pending':
          // "Restore" must survive a reload, so the server records it. Other ways into
          // pending (cancel, undo) already hold the server's state.
          if (before.phase === 'dismissed') await this.api.restoreClaim(p, j, number);
          break;
        case 'undoing':
          await this.api.undoClaim(p, j, number, after.backup ?? '', after.forceUndo);
          this.claims = this.claims.map((c) => (c.number === number ? { ...c, status: 'pending' } : c));
          this.dispatch(number, { type: 'undo-ok' });
          void this.syncAfterUndo(number);
          break;
        case 'cv-loading': {
          const options = await this.api.claimCvOptions(p, j, number, this.branchFrom);
          this.dispatch(number, { type: 'cv-ok', sourceId: options.source_id, entries: options.entries });
          break;
        }
        case 'cv-saving': {
          const revision = await this.api.saveClaimCvRevision(p, j, number, {
            wording: after.cvDraft.trim(),
            replace_at: after.placement === 'replace' ? after.replaceAt : null,
            source_id: after.cvOptions!.sourceId,
            base_revision: this.branchFrom,
          });
          this.inserts = [...this.inserts, {
            claim: number,
            anchor: anchorFor(claim.attach_to),
            text: after.cvDraft.trim(),
            replaceAt: after.placement === 'replace' ? after.replaceAt : null,
          }];
          this.revisions = [{ id: revision, claim: number, pages: null }, ...this.revisions];
          void this.api.claimRevisions(p, j).then((r) => {
            this.revisions = r.revisions.map((x) => ({ id: String(x.id), claim: Number(x.claim), pages: typeof x.pages === 'number' ? x.pages : null }));
          }, () => undefined);
          // The new revision is now the newest: show it (and, with the server, copy it into Revisions/).
          this.branchFrom = null;
          this.choice = 'auto';
          void this.refreshTimeline().then(async () => {
            if (this.timeline.length === 0) return;
            // Unsaved edits are placed by position in the version they were made on; the new one has an added line.
            const count = this.edit.count;
            if (count > 0) this.say(`Your ${count} unsaved ${count === 1 ? 'edit was' : 'edits were'} set aside because the CV changed. Make ${count === 1 ? 'it' : 'them'} again on the new version.`);
            this.adoptDensity();
            await this.edit.refresh();
          });
          this.dispatch(number, { type: 'approve-ok', revision });
          break;
        }
      }
    } catch (error) {
      const message = messageOf(error);
      const failed: Partial<Record<CardState['phase'], CardEvent>> = {
        planning: { type: 'plan-failed', message },
        accepting: { type: 'accept-failed', message },
        undoing: {
          type: 'undo-failed',
          message: error instanceof ApiError && error.code === 'profile_changed'
            ? `${message} Choose "Restore anyway" to go ahead, or Cancel to keep your profile as it is.`
            : message,
          needsForce: error instanceof ApiError && error.code === 'profile_changed',
        },
        'cv-loading': { type: 'cv-failed', message },
        'cv-saving': { type: 'approve-failed', message },
      };
      const event = failed[after.phase];
      if (event) this.dispatch(number, event);
      else if (after.phase === 'pending' && before.phase === 'dismissed') {
        // The restore was not recorded: show it dismissed again, and say why.
        this.cards = this.cards.map((c) => (c.number === number ? { ...c, phase: 'dismissed', error: `Not restored: ${message}` } : c));
        this.say(`S${number}: not restored. ${message}`);
      } else if (after.phase === 'dismissed') {
        // The dismissal was not recorded: bring the card back and say why.
        this.dispatch(number, { type: 'restore' });
        this.cards = this.cards.map((c) => (c.number === number ? { ...c, error: `Not dismissed: ${message}` } : c));
        this.say(`S${number}: not dismissed. ${message}`);
      }
    }
  }
}

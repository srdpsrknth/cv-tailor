import { ApiError } from '../api/http';
import type { ApiClient } from '../api/types';
import type { EstimateView, ModelsResponse, NewOptions, PostingImport, PostingReading, WorkRule } from '../api/newapp';
import { clearHandoff, peekHandoff, type PostingHandoff } from './handoff';
import { initialRun, isActive, isTerminal, postingUrlProblem, provenanceFor, reduceRun, type Provenance, type RunAction, type RunState } from './newapp';
import { runSpend } from './runspend.svelte';

export type EstimateStatus = 'idle' | 'loading' | 'ready' | 'error' | 'offline';

/**
 * Where the posting text in the form came from (ADR 0033 §9): typed or pasted by the user,
 * the full posting read from its page, or only the job board's short text.
 */
export type TextOrigin = 'manual' | 'full' | 'snippet';
/** Reading a posting page: a pasted link (R20) or the full text of a Jobs result (R19). */
export type LinkStatus = 'idle' | 'reading' | 'read' | 'failed';
/** The full-posting read for a Jobs result also knows when leaving the screen stopped it. */
export type FullStatus = LinkStatus | 'interrupted';
/** What a full-posting read needs to be tried again. */
interface FullRequest { url: string; source: string }

const STORE_KEY = 'cvtailor.newapp.run';

/** Drafts survive a trip to another screen, but not a candidate switch (ADR 0022). */
interface Draft {
  epoch: number;
  text: string;
  company: string;
  role: string;
  country: string;
  layoutId: string;
  model: string;
  touched: Touched;
  url: string;
  postedOn: string;
  handoffProvenance: Provenance | null;
  questionsText: string;
  textOrigin?: TextOrigin;
  userEdited?: boolean;
  /** A full-posting read that was still running, or failed, when the screen was left. */
  fullRequest?: FullRequest | null;
}
type Touched = { company: boolean; role: boolean; country: boolean };
const drafts = new Map<string, Draft>();

const isNetworkError = (e: unknown): boolean => !(e instanceof ApiError) && e instanceof TypeError;
const messageOf = (e: unknown): string =>
  e instanceof ApiError ? e.message : isNetworkError(e) ? 'The CV Tailor server did not answer.' : e instanceof Error ? e.message : 'Something went wrong.';

function storedRun(profileId: string): string | null {
  try {
    return (JSON.parse(localStorage.getItem(STORE_KEY) ?? '{}') as Record<string, string>)[profileId] ?? null;
  } catch {
    return null;
  }
}
function storeRun(profileId: string, runId: string | null): void {
  try {
    const all = JSON.parse(localStorage.getItem(STORE_KEY) ?? '{}') as Record<string, string>;
    if (runId) all[profileId] = runId;
    else delete all[profileId];
    localStorage.setItem(STORE_KEY, JSON.stringify(all));
  } catch {
    // Storage may be unavailable; a reload then simply finds the run through the server's list.
  }
}

/** What a run was started with, kept for the tab's lifetime so a reload can still say what is being drafted. */
const SENT_KEY = 'cvtailor.newapp.sent';
interface Sent { text: string; company: string; role: string; country: string; layoutId: string; url?: string; postedOn?: string; questions?: number }
function keepSent(profileId: string, sent: Sent | null): void {
  try {
    if (sent) sessionStorage.setItem(`${SENT_KEY}.${profileId}`, JSON.stringify(sent));
    else sessionStorage.removeItem(`${SENT_KEY}.${profileId}`);
  } catch {
    // Without storage the progress screen simply shows less about the posting after a reload.
  }
}
function readSent(profileId: string): Sent | null {
  try {
    return JSON.parse(sessionStorage.getItem(`${SENT_KEY}.${profileId}`) ?? 'null') as Sent | null;
  } catch {
    return null;
  }
}

/**
 * One candidate's New application screen: the posting and its fields, the options, the
 * before-run estimate, and the run (start, follow, cancel, reattach). The screen is keyed on
 * the candidate epoch, so a switch discards this store (ADR 0022).
 */
export class NewAppStore {
  text = $state('');
  company = $state('');
  role = $state('');
  country = $state('');
  layoutId = $state('automatic');
  /** A curated model id; '' means the configured model. */
  model = $state('');
  /** Where the posting was published (http or https), saved with the application. Optional. */
  url = $state('');
  /** When it was posted, as a date field value (YYYY-MM-DD). Optional. */
  postedOn = $state('');
  /** The portal's questions, pasted with the posting, one block per question. Optional. */
  questionsText = $state('');
  /** How many questions the server read from `questionsText` (null while checking). */
  questionCount = $state<number | null>(0);
  questionsError = $state('');
  /** Provenance from a Jobs hand-off; its source and hand-over time apply while its URL is kept. */
  handoffProvenance = $state<Provenance | null>(null);

  reading = $state<PostingReading | null>(null);
  readingError = $state('');
  options = $state<NewOptions | null>(null);
  models = $state<ModelsResponse | null>(null);
  rule = $state<WorkRule | null>(null);
  estimate = $state<EstimateView | null>(null);
  estimateStatus = $state<EstimateStatus>('idle');
  estimateError = $state('');
  /** The paid-confirm group is open. */
  confirming = $state(false);
  startError = $state('');
  cancelError = $state('');
  loadError = $state('');
  /** Where the posting text came from; any edit by the user makes it `manual`. */
  textOrigin = $state<TextOrigin>('manual');
  /** The "Paste a posting link" field (R20). */
  link = $state('');
  linkStatus = $state<LinkStatus>('idle');
  linkError = $state('');
  /** What was read from the link, shown for checking before it fills the form. */
  linkPreview = $state<PostingImport | null>(null);
  /** Reading the full posting for a Jobs result that only had a snippet (R19). */
  fullStatus = $state<FullStatus>('idle');
  /** The user typed in the posting box since it was last filled from Jobs or a link. */
  userEdited = $state(false);
  /** The read to try again after a failure or an interrupted read. */
  fullRequest = $state<FullRequest | null>(null);
  fullError = $state('');
  /** The board the hand-off came from, in words, for the status line. */
  fullSource = $state('');
  /** A posting chosen in Jobs while this form already held other text: waits for the user's choice. */
  pendingHandoff = $state<PostingHandoff | null>(null);
  run = $state<RunState>(initialRun());
  /** How many portal questions were sent with the run in progress (for the progress screen). */
  sentQuestions = $state(0);

  private touched: Touched = { company: false, role: false, country: false };
  private timers: Record<string, ReturnType<typeof setTimeout> | undefined> = {};
  private seqs = { parse: 0, rule: 0, estimate: 0, questions: 0, link: 0, full: 0 };
  private subscription: { close(): void } | null = null;
  private disposed = false;

  constructor(
    private readonly api: ApiClient,
    readonly profileId: string,
    private readonly epoch: number,
    private readonly debounce = { parse: 350, estimate: 500, rule: 150 },
  ) {
    const saved = drafts.get(profileId);
    if (saved && saved.epoch === epoch) {
      this.text = saved.text;
      this.company = saved.company;
      this.role = saved.role;
      this.country = saved.country;
      this.layoutId = saved.layoutId;
      this.model = saved.model;
      this.touched = { ...saved.touched };
      this.url = saved.url;
      this.postedOn = saved.postedOn;
      this.handoffProvenance = saved.handoffProvenance;
      this.textOrigin = saved.textOrigin ?? 'manual';
      this.userEdited = saved.userEdited ?? false;
      if (saved.fullRequest) {
        this.fullRequest = saved.fullRequest;
        this.fullSource = saved.fullRequest.source;
        this.fullStatus = 'interrupted';
      }
      this.questionsText = saved.questionsText;
    }
  }

  // --- derived facts -------------------------------------------------------------------

  /** Unsent text that a candidate switch would lose. */
  get dirty(): boolean {
    return (this.text.trim() !== '' || this.questionsText.trim() !== '') && this.run.phase === 'idle';
  }
  /** Why the posting URL cannot be saved, or null when it is empty or a plain http(s) address. */
  get urlProblem(): string | null {
    return postingUrlProblem(this.url);
  }
  /** What is saved about where the posting came from, or null when nothing was entered. */
  get provenance(): Provenance | null {
    return provenanceFor(this.url, this.postedOn, this.handoffProvenance);
  }
  get valid(): boolean {
    return this.reading?.valid === true;
  }
  get busy(): boolean {
    return isActive(this.run.phase);
  }
  get balanceCvPages(): boolean {
    return this.options?.layouts.find((l) => l.id === this.layoutId)?.balance_cv_pages ?? false;
  }
  get chosenModel(): string | null {
    return this.model || null;
  }
  /** Why the paid button is disabled, in words, or null when it is available. */
  get blocker(): string | null {
    if (this.text.trim() === '') return 'Paste a posting to continue.';
    if (this.urlProblem) return this.urlProblem;
    if (this.questionsError) return this.questionsError;
    if (!this.reading) return 'Checking the posting.';
    if (!this.reading.valid) return this.reading.message ?? 'The posting cannot be used yet.';
    if (this.estimateStatus === 'loading' || this.estimateStatus === 'idle') return 'Working out the estimate.';
    if (this.estimateStatus !== 'ready' || !this.estimate) return 'The estimate is not available, so the cost is unknown.';
    return null;
  }
  /** The midpoint-free figure for the trigger: the expected high end rounded for display. */
  get triggerCost(): number | null {
    return this.estimate ? this.estimate.expected_cost_usd.high : null;
  }

  // --- setup ---------------------------------------------------------------------------

  async init(): Promise<void> {
    const results = await Promise.allSettled([
      this.api.newOptions(this.profileId),
      this.api.listModels(),
      this.api.runVocabulary(),
    ]);
    if (this.disposed) return;
    if (results[0].status === 'fulfilled') this.options = results[0].value;
    if (results[1].status === 'fulfilled') this.models = results[1].value;
    if (results[2].status === 'fulfilled') {
      const vocabulary = Object.entries(results[2].value.stages as Record<string, string>);
      if (this.run.phase === 'idle') this.run = initialRun(vocabulary);
    }
    const failed = results.find((r) => r.status === 'rejected');
    this.loadError = failed && failed.status === 'rejected' ? messageOf(failed.reason) : '';
    if (this.text.trim() !== '') {
      void this.runParse();
      if (this.country) void this.runRule();
    }
    if (this.questionsText.trim() !== '') void this.runQuestions().catch(() => undefined);
    await this.reattach();
    if (!this.disposed) this.takeHandoff();
  }

  // --- hand-off from Jobs (WP11) -------------------------------------------------------

  /**
   * A posting chosen with "Use this posting" in Jobs (lib/handoff.ts), for this candidate only.
   * An empty form takes it at once; text the user already has is never replaced without asking.
   * While a run is going the hand-off simply waits.
   */
  private takeHandoff(): void {
    if (this.run.phase !== 'idle') return;
    const handoff = peekHandoff(this.profileId);
    if (!handoff) return;
    // A result with no description can still come over when its page can be read (R19).
    const fetchable = (handoff.description_kind ?? 'full') !== 'full' && !!handoff.provenance?.url;
    if (handoff.job_description.trim() === '' && !fetchable) return;
    if (this.text.trim() === '' || this.text === handoff.job_description) this.useHandoff(handoff);
    else this.pendingHandoff = handoff;
  }

  /** Fill the form from a hand-off: the source's company, role and verified country win over parsing. */
  useHandoff(handoff: PostingHandoff | null = this.pendingHandoff): void {
    if (!handoff) return;
    this.pendingHandoff = null;
    clearHandoff();
    this.company = handoff.company;
    this.role = handoff.role;
    const code = handoff.work_country.trim();
    // The field shows country names; the source gives an ISO code only when it verified one.
    this.country = code ? (this.options?.countries.find((c) => c.code === code)?.name ?? code) : '';
    this.touched = { company: handoff.company !== '', role: handoff.role !== '', country: code !== '' };
    // Where the posting came from travels with it, and is saved with the application.
    const from = handoff.provenance ?? {};
    this.handoffProvenance = {
      url: from.url ?? null, source: from.source ?? null, posted_at: from.posted_at ?? null, transferred_at: from.transferred_at ?? null,
    };
    this.url = from.url ?? '';
    this.postedOn = (from.posted_at ?? '').slice(0, 10);
    this.setText(handoff.job_description);
    const kind = handoff.description_kind ?? 'full';
    this.textOrigin = kind === 'full' ? 'full' : 'snippet';
    if (this.country) this.later('rule', this.debounce.rule, () => this.runRule());
    this.userEdited = false;
    if (kind !== 'full' && from.url) void this.readFullPosting(from.url, from.source ?? '');
  }

  /**
   * R19: the board published only a snippet (or nothing), so read the full posting from its
   * page through the server's safe importer. The user's choice in Jobs started this; it runs
   * once. The text is replaced only while the form still holds the board's text, so an edit
   * the user made meanwhile is never overwritten. A refusal leaves the form as it is.
   */
  async readFullPosting(url: string, source: string): Promise<void> {
    const seq = ++this.seqs.full;
    this.fullStatus = 'reading';
    this.fullError = '';
    this.fullSource = source;
    this.fullRequest = { url, source };
    try {
      const read = await this.api.importUrl(this.profileId, url);
      if (this.disposed || seq !== this.seqs.full) return;
      this.fullRequest = null;
      // An explicit flag, not a text comparison: an empty snippet must not match a box the
      // user typed in and then cleared.
      if (!this.userEdited && this.run.phase === 'idle') {
        this.setText(read.description);
        this.textOrigin = 'full';
        this.fullStatus = 'read';
      } else {
        this.fullStatus = 'idle';
      }
    } catch (e) {
      if (this.disposed || seq !== this.seqs.full) return;
      this.fullStatus = 'failed';
      this.fullError = messageOf(e);
    }
  }

  dismissFullStatus(): void {
    this.seqs.full++;
    this.fullStatus = 'idle';
    this.fullError = '';
    this.fullRequest = null;
  }

  /** Try the full-posting read again after a failure, or after leaving the screen stopped it. */
  retryFullPosting(): void {
    const request = this.fullRequest;
    if (request && this.run.phase === 'idle') void this.readFullPosting(request.url, request.source);
  }

  /** The user's own typing in the posting box (the box's input handler). */
  editText(value: string): void {
    this.userEdited = true;
    this.setText(value);
  }

  // --- a pasted posting link (R20) -----------------------------------------------------

  setLink(value: string): void {
    this.link = value;
    if (this.linkStatus === 'failed') {
      this.linkStatus = 'idle';
      this.linkError = '';
    }
  }

  /** One user-started read of the page; nothing in the form changes until `useLinkPreview`. */
  async readLink(): Promise<void> {
    const url = this.link.trim();
    if (!url) {
      this.linkStatus = 'failed';
      this.linkError = 'Paste the link to the posting first.';
      return;
    }
    const seq = ++this.seqs.link;
    this.linkStatus = 'reading';
    this.linkError = '';
    this.linkPreview = null;
    try {
      const read = await this.api.importUrl(this.profileId, url);
      if (this.disposed || seq !== this.seqs.link) return;
      this.linkPreview = read;
      this.linkStatus = 'read';
    } catch (e) {
      if (this.disposed || seq !== this.seqs.link) return;
      this.linkStatus = 'failed';
      this.linkError = messageOf(e);
    }
  }

  /** Fill the form from the checked preview; every field stays editable afterwards. */
  useLinkPreview(): void {
    const read = this.linkPreview;
    if (!read || this.run.phase !== 'idle') return;
    this.company = read.company;
    this.role = read.title;
    const code = read.country.trim();
    this.country = code ? (this.options?.countries.find((c) => c.code === code)?.name ?? (read.country_name || code)) : '';
    this.touched = { company: read.company !== '', role: read.title !== '', country: code !== '' };
    const from = read.provenance;
    this.handoffProvenance = {
      url: from.url ?? null, source: from.source ?? null, posted_at: from.posted_at ?? null, transferred_at: from.transferred_at ?? null,
    };
    this.url = from.url ?? '';
    this.postedOn = (read.date_posted ?? '').slice(0, 10);
    this.setText(read.description);
    this.textOrigin = 'full';
    this.userEdited = false;
    this.linkPreview = null;
    this.linkStatus = 'idle';
    this.link = '';
    this.seqs.full++;
    this.fullStatus = 'idle';
    this.fullRequest = null;
    if (this.country) this.later('rule', this.debounce.rule, () => this.runRule());
  }

  discardLinkPreview(): void {
    this.seqs.link++;
    this.linkPreview = null;
    this.linkStatus = 'idle';
  }

  /** Keep the text already in the form and drop the waiting hand-off. */
  dismissHandoff(): void {
    this.pendingHandoff = null;
    clearHandoff();
  }

  dispose(): void {
    this.disposed = true;
    for (const t of Object.values(this.timers)) if (t) clearTimeout(t);
    this.subscription?.close();
    this.subscription = null;
    if (this.run.phase === 'idle' || this.text.trim() !== '') {
      drafts.set(this.profileId, {
        epoch: this.epoch, text: this.text, company: this.company, role: this.role, country: this.country,
        layoutId: this.layoutId, model: this.model, touched: { ...this.touched },
        url: this.url, postedOn: this.postedOn, handoffProvenance: this.handoffProvenance, questionsText: this.questionsText,
        textOrigin: this.textOrigin, userEdited: this.userEdited,
        fullRequest: this.fullStatus === 'reading' || this.fullStatus === 'failed' || this.fullStatus === 'interrupted' ? this.fullRequest : null,
      });
    }
    runSpend.clear();
  }

  // --- inputs --------------------------------------------------------------------------

  private later(key: 'parse' | 'rule' | 'estimate' | 'questions', wait: number, work: () => Promise<void>): void {
    clearTimeout(this.timers[key]);
    this.timers[key] = setTimeout(() => { void work(); }, wait);
  }

  setText(value: string): void {
    this.text = value;
    this.textOrigin = 'manual';
    this.confirming = false;
    this.startError = '';
    if (value.trim() === '') {
      this.reading = null;
      this.estimate = null;
      this.estimateStatus = 'idle';
      return;
    }
    // The estimate on screen was for the old text: block the paid trigger now, not only
    // once the debounced re-read starts, so it cannot be confirmed against a stale figure.
    this.estimateStatus = 'loading';
    this.later('parse', this.debounce.parse, () => this.runParse());
  }

  setField(field: 'company' | 'role', value: string): void {
    this[field] = value;
    this.touched[field] = true;
    this.afterFieldChange();
  }

  setCountry(value: string): void {
    this.country = value;
    this.touched.country = true;
    this.later('rule', this.debounce.rule, () => this.runRule());
    this.afterFieldChange();
  }

  setUrl(value: string): void {
    this.url = value;
    this.confirming = false;
  }

  setPostedOn(value: string): void {
    this.postedOn = value;
    this.confirming = false;
  }

  /** The portal's questions. The server splits them (one block per question), so the count is its own. */
  setQuestions(value: string): void {
    this.questionsText = value;
    this.confirming = false;
    if (value.trim() === '') {
      this.questionCount = 0;
      this.questionsError = '';
      return;
    }
    this.questionCount = null;
    this.later('questions', this.debounce.parse, () => this.runQuestions().then(() => undefined, () => undefined));
  }

  private questionList: string[] = [];

  async runQuestions(): Promise<string[]> {
    const seq = ++this.seqs.questions;
    const text = this.questionsText;
    if (text.trim() === '') {
      this.questionList = [];
      this.questionCount = 0;
      this.questionsError = '';
      return [];
    }
    try {
      const { questions } = await this.api.splitQuestions(text);
      if (seq === this.seqs.questions && !this.disposed) {
        this.questionList = questions;
        this.questionCount = questions.length;
        this.questionsError = '';
      }
      return questions;
    } catch (e) {
      if (seq === this.seqs.questions && !this.disposed) {
        this.questionCount = null;
        this.questionsError = `The portal questions could not be read. ${messageOf(e)}`;
      }
      throw e;
    }
  }

  setLayout(id: string): void {
    this.layoutId = id;
    this.confirming = false;
  }

  setModel(id: string): void {
    this.model = id;
    this.afterFieldChange();
  }

  private afterFieldChange(): void {
    this.confirming = false;
    if (this.valid) {
      this.estimateStatus = 'loading';
      this.later('estimate', this.debounce.estimate, () => this.runEstimate());
    }
  }

  async runParse(): Promise<void> {
    const seq = ++this.seqs.parse;
    const text = this.text;
    try {
      const reading = await this.api.parsePosting(this.profileId, text);
      if (seq !== this.seqs.parse || this.disposed) return;
      this.reading = reading;
      this.readingError = '';
      // Read values fill a field only until the person has edited it.
      if (reading.valid || reading.company || reading.role) {
        if (!this.touched.company && reading.company) this.company = reading.company;
        if (!this.touched.role && reading.role) this.role = reading.role;
        if (!this.touched.country && reading.work_country) {
          this.country = reading.work_country;
          void this.runRule();
        }
      }
      if (reading.valid) {
        this.estimateStatus = 'loading';
        await this.runEstimate();
      } else {
        this.estimate = null;
        this.estimateStatus = 'idle';
      }
    } catch (e) {
      if (seq !== this.seqs.parse || this.disposed) return;
      this.readingError = messageOf(e);
      this.estimateStatus = isNetworkError(e) ? 'offline' : 'error';
    }
  }

  async runRule(): Promise<void> {
    const seq = ++this.seqs.rule;
    try {
      const rule = await this.api.workRule(this.profileId, this.country);
      if (seq === this.seqs.rule && !this.disposed) this.rule = rule;
    } catch {
      if (seq === this.seqs.rule && !this.disposed) this.rule = null;
    }
  }

  async runEstimate(): Promise<void> {
    const seq = ++this.seqs.estimate;
    this.estimateStatus = 'loading';
    try {
      const estimate = await this.api.estimate(this.profileId, {
        job_description: this.text,
        company: this.company.trim() || null,
        role: this.role.trim() || null,
        work_country: this.country.trim() || null,
        model: this.chosenModel,
      });
      if (seq !== this.seqs.estimate || this.disposed) return;
      this.estimate = estimate;
      this.estimateStatus = 'ready';
      this.estimateError = '';
    } catch (e) {
      if (seq !== this.seqs.estimate || this.disposed) return;
      this.estimate = null;
      this.estimateStatus = isNetworkError(e) ? 'offline' : 'error';
      this.estimateError = messageOf(e);
    }
  }

  // --- the paid run --------------------------------------------------------------------

  /** Open the confirm group. Nothing is sent. */
  openConfirm(): void {
    if (this.blocker === null) this.confirming = true;
  }
  closeConfirm(): void {
    this.confirming = false;
  }

  /** The user's explicit confirmation: the only place `confirm_paid: true` is set. */
  async startPaid(): Promise<void> {
    if (this.blocker !== null || !this.confirming || this.busy) return;
    this.confirming = false;
    this.startError = '';
    this.cancelError = '';
    this.dispatch({ type: 'starting' });
    try {
      // Read the questions again, so what is saved is exactly what is in the box now.
      const questions = this.questionsText.trim() === '' ? [] : await this.runQuestions();
      const started = await this.api.startRun(this.profileId, {
        job_description: this.text,
        company: this.company.trim() || null,
        role: this.role.trim() || null,
        work_country: this.country.trim() || null,
        balance_cv_pages: this.balanceCvPages,
        model: this.chosenModel,
        provenance: this.provenance,
        portal_questions: questions,
        confirm_paid: true,
      });
      storeRun(this.profileId, started.run_id);
      this.sentQuestions = questions.length;
      keepSent(this.profileId, {
        text: this.text, company: this.company, role: this.role, country: this.country, layoutId: this.layoutId,
        url: this.url, postedOn: this.postedOn, questions: questions.length,
      });
      drafts.delete(this.profileId);
      await this.follow(started.run_id);
    } catch (e) {
      if (e instanceof ApiError && e.code === 'run_active') {
        // A run for this candidate is already going (another tab, or before a reload): follow it.
        this.startError = 'A draft is already running for this candidate. Showing its progress.';
        const active = (await this.api.listRuns(this.profileId).catch(() => [])).find((r) => r.state === 'running');
        if (active) { storeRun(this.profileId, active.run_id); await this.follow(active.run_id); return; }
      }
      this.run = { ...this.run, phase: 'idle' };
      this.startError = messageOf(e);
    }
  }

  private dispatch(action: RunAction): void {
    this.run = reduceRun(this.run, action);
    if (action.type === 'event') {
      if (this.run.connection !== 'live') this.run = reduceRun(this.run, { type: 'connection', value: 'live' });
      if (this.run.spendUsd !== null) runSpend.set(this.run.spendUsd);
    }
  }

  /** Replay a run's buffered events, then follow it live. Safe to call after a reload. */
  async follow(runId: string): Promise<void> {
    this.subscription?.close();
    this.subscription = null;
    let status;
    try {
      status = await this.api.getRun(this.profileId, runId);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        storeRun(this.profileId, null);
        this.dispatch({ type: 'begin', runId });
        this.dispatch({ type: 'lost' });
      } else {
        this.dispatch({ type: 'begin', runId });
        this.dispatch({ type: 'connection', value: 'offline' });
      }
      return;
    }
    if (this.disposed) return;
    this.dispatch({ type: 'begin', runId });
    this.run = { ...this.run, cancelRequested: status.cancel_requested };
    for (const event of status.events ?? []) this.dispatch({ type: 'event', event });
    if (status.outcome) this.dispatch({ type: 'outcome', outcome: status.outcome });
    if (status.state === 'finished' || isTerminal(this.run.phase)) {
      await this.settle();
      return;
    }
    this.dispatch({ type: 'connection', value: 'live' });
    this.subscription = this.api.subscribeRun(
      this.profileId,
      runId,
      (event) => {
        this.dispatch({ type: 'event', event });
        if (isTerminal(this.run.phase)) void this.settle();
      },
      {
        after: this.run.lastSeq,
        onError: () => this.dispatch({ type: 'connection', value: navigator.onLine === false ? 'offline' : 'reconnecting' }),
      },
    );
  }

  /** A run ended: learn the server's classification, and refresh the month's spend. */
  private async settle(): Promise<void> {
    this.subscription?.close();
    this.subscription = null;
    const runId = this.run.runId;
    if (runId) {
      const status = await this.api.getRun(this.profileId, runId).catch(() => null);
      if (status?.outcome && !this.disposed) this.dispatch({ type: 'outcome', outcome: status.outcome });
    }
    runSpend.set(this.run.spendUsd);
    runSpend.refreshMonth();
  }

  /** Try the connection again after "offline". */
  async reconnect(): Promise<void> {
    if (this.run.runId) await this.follow(this.run.runId);
    else await this.runParse();
  }

  async cancel(): Promise<void> {
    const runId = this.run.runId;
    if (!runId || !isActive(this.run.phase)) return;
    this.cancelError = '';
    try {
      await this.api.cancelRun(this.profileId, runId);
      this.dispatch({ type: 'cancel-requested' });
    } catch (e) {
      this.cancelError = `Cancel was not sent: ${messageOf(e)} The run may still be going.`;
    }
  }

  /** After the end state: back to the posting with its text kept. */
  backToPosting(): void {
    this.subscription?.close();
    this.subscription = null;
    storeRun(this.profileId, null);
    keepSent(this.profileId, null);
    runSpend.clear();
    this.run = reduceRun(this.run, { type: 'reset' });
    this.startError = '';
    this.cancelError = '';
  }

  /** After a finished run: a blank form for the next posting. */
  startAnother(): void {
    this.backToPosting();
    this.text = '';
    this.company = '';
    this.role = '';
    this.country = '';
    this.touched = { company: false, role: false, country: false };
    this.reading = null;
    this.estimate = null;
    this.estimateStatus = 'idle';
    this.rule = null;
    this.url = '';
    this.postedOn = '';
    this.handoffProvenance = null;
    this.textOrigin = 'manual';
    this.link = '';
    this.linkPreview = null;
    this.linkStatus = 'idle';
    this.linkError = '';
    this.fullStatus = 'idle';
    this.fullError = '';
    this.fullRequest = null;
    this.userEdited = false;
    this.questionsText = '';
    this.questionList = [];
    this.questionCount = 0;
    this.questionsError = '';
  }

  private async reattach(): Promise<void> {
    let runId = storedRun(this.profileId);
    if (!runId) {
      const runs = await this.api.listRuns(this.profileId).catch(() => []);
      runId = runs.find((r) => r.state === 'running')?.run_id ?? null;
      if (runId) storeRun(this.profileId, runId);
    }
    if (runId && !this.disposed) {
      const sent = this.text.trim() === '' ? readSent(this.profileId) : null;
      if (sent) {
        Object.assign(this, { text: sent.text, company: sent.company, role: sent.role, country: sent.country, layoutId: sent.layoutId });
        this.url = sent.url ?? '';
        this.postedOn = sent.postedOn ?? '';
        this.sentQuestions = sent.questions ?? 0;
      }
      await this.follow(runId);
    }
  }
}

// Migration Console: basic version (DECISIONS D-44). "Delete migrated quote" comes later (B3).
// Phase 16: after the migration the service reprices the batch; polling continues until the reprice is done.
// Phase 17: "Reprice Selected" (a batch of Type Reprice) and the Migration / Reprice Status filters.
// Phase 29: this component is the Quotes tab; the Contracts tab is c-contract-migration-panel (no shared state).
// Phase 40 (D-161): quotes grouped in one collapsible section per account, with an Account lookup filter. UI only.
// Phase 40 (D-162): an eye icon next to each checkbox opens the "View lines" pop-up (c-quote-lines-modal).
// Phase 40 (D-163): four status tabs (Pending / Successful / Failed / All) replace the Migration and Reprice Status filters.
// Phase 40 (D-164): a Quote Status filter (SBQQ__Status__c) beside the Account search; the Status column is removed.
import { LightningElement, wire } from 'lwc';
import { getObjectInfo, getPicklistValues } from 'lightning/uiObjectInfoApi';
import QUOTE_OBJECT from '@salesforce/schema/SBQQ__Quote__c';
import QUOTE_STATUS_FIELD from '@salesforce/schema/SBQQ__Quote__c.SBQQ__Status__c';
import { ShowToastEvent } from 'lightning/platformShowToastEvent';
import { refreshApex } from '@salesforce/apex';
import getQuotes from '@salesforce/apex/MigrationConsoleController.getQuotes';
import startMigration from '@salesforce/apex/MigrationConsoleController.startMigration';
import getBatchStatus from '@salesforce/apex/MigrationConsoleController.getBatchStatus';
import retryFailed from '@salesforce/apex/MigrationConsoleController.retryFailed';
import startReprice from '@salesforce/apex/MigrationConsoleController.startReprice';
import MappingReviewModal from 'c/mappingReviewModal';
import QuoteLinesModal from 'c/quoteLinesModal';
import AutomationSettingsModal from 'c/automationSettingsModal';
import { confirmAutomation } from 'c/automationGate';

const POLL_MS = 5000;
const TERMINAL = ['Dispatch Failed', 'Completed', 'Completed With Errors'];
const REPRICE_TERMINAL = ['Completed', 'Completed With Errors', 'Skipped'];
const REPRICE_WAIT_POLLS = 24;   // stop waiting for a reprice that never starts (e.g. an old service) after ~2 min

// Phase 40 (D-163): every quote is in exactly one status tab besides All, from its job's two statuses
const STATUS_TABS = [
    { value: 'all', label: 'All quotes', note: 'Matching the filters' },
    { value: 'pending', label: 'Pending', note: 'Still to migrate or reprice' },
    { value: 'success', label: 'Successful', note: 'Migrated and repriced' },
    { value: 'failed', label: 'Failed', note: 'Need a retry' }
];
function statusTabOf(q) {
    if (q.migrationStatus === 'Failed' || q.repriceStatus === 'Failed') {
        return 'failed';
    }
    if (q.migrationStatus === 'Succeeded' && q.repriceStatus === 'Succeeded') {
        return 'success';
    }
    return 'pending';   // not migrated, migration running, or the reprice not (yet) succeeded
}

const QUOTE_COLUMNS = [
    { type: 'button-icon', fixedWidth: 44, typeAttributes: { iconName: 'utility:preview', name: 'view_lines',
        title: 'View lines', alternativeText: 'View lines', variant: 'bare' } },
    { label: 'Test Case', fieldName: 'testCase', initialWidth: 300 },
    { label: 'CPQ Quote', fieldName: 'url', type: 'url', typeAttributes: { label: { fieldName: 'name' }, target: '_blank' } },
    { label: 'Type', fieldName: 'type' },
    { label: 'Net Amount', fieldName: 'netAmount', type: 'currency' },
    { label: 'Lines', fieldName: 'lineCount', type: 'number' },
    { label: 'Migration Status', fieldName: 'migrationStatus' },
    { label: 'Reprice Status', fieldName: 'repriceStatus' },
    { label: 'RCA Quote', fieldName: 'rcaUrl', type: 'url', typeAttributes: { label: { fieldName: 'rcaLabel' }, target: '_blank' } }
];

const JOB_COLUMNS = [
    { label: 'Job', fieldName: 'Name' },
    { label: 'Test Case', fieldName: 'testCase' },
    { label: 'CPQ Quote', fieldName: 'cpqQuoteName' },
    { label: 'Status', fieldName: 'Status__c' },
    { label: 'Error Code', fieldName: 'Error_Code__c' },
    { label: 'Error Message', fieldName: 'Error_Message__c', wrapText: true },
    { label: 'Attempt', fieldName: 'Attempt__c', type: 'number' },
    { label: 'Reprice Status', fieldName: 'Reprice_Status__c' },
    { label: 'Reprice Error', fieldName: 'Reprice_Error__c', wrapText: true }
];

// Phase 40: the Quotes tab groups the listed quotes by account (UI only; getQuotes is unchanged)
const NO_ACCOUNT = '(No account)';
const IN_PROGRESS = ['Queued', 'Extracting', 'Validating', 'Transforming', 'Loading'];
const accountKey = (q) => q.accountName || NO_ACCOUNT;

// status counts shown as coloured pills on a collapsed account card
function failedCount(rows) {
    return rows.filter((q) => q.migrationStatus === 'Failed' || q.repriceStatus === 'Failed').length;
}

function passedCount(rows) {
    return rows.filter((q) => q.statusTab === 'success').length;
}

// batch status as a pill (dot + label), the Renewal workspace status style
function batchBadge(status) {
    if (status === 'Completed') {
        return 'mc-pill mc-pill--success';
    }
    if (status === 'Completed With Errors' || status === 'Skipped') {
        return 'mc-pill mc-pill--warn';
    }
    if (status === 'Dispatch Failed') {
        return 'mc-pill mc-pill--error';
    }
    return 'mc-pill';
}

// UI only: tile tone of each status tab (colour + icon in c/migrationTheme)
const TAB_TONE = { all: 'all', pending: 'pending', success: 'success', failed: 'failed' };

// Console views retain their own selection and batch state.
const VIEWS = [
    { value: 'quotes', label: 'Quotes' },
    { value: 'contracts', label: 'Contracts' },
    { value: 'products', label: 'Products' }
];

// UI only: "2 of 4 done" beside the quote count of an account card
function doneSummary(rows) {
    return ' · ' + rows.filter((q) => q.statusTab === 'success').length + ' of ' + rows.length + ' done';
}

// UI only: failed jobs grouped by their error code, for the failure insights card
function failureGroups(jobs) {
    const groups = new Map();
    (jobs || []).forEach((j) => {
        let code;
        let msg;
        if (j.Status__c === 'Failed') {
            code = j.Error_Code__c || 'UNKNOWN_ERROR';
            msg = j.Error_Message__c;
        } else if (j.Reprice_Status__c === 'Failed') {
            code = 'REPRICE_FAILED';
            msg = j.Reprice_Error__c;
        } else {
            return;
        }
        if (!groups.has(code)) {
            groups.set(code, { code, count: 0, message: msg, quotes: [] });
        }
        const g = groups.get(code);
        g.count += 1;
        g.message = g.message || msg;
        g.quotes.push(j.cpqQuoteName);
    });
    return [...groups.values()].sort((x, y) => y.count - x.count).map((g) => ({
        ...g,
        key: g.code,
        countLabel: g.count + ' ×',
        message: g.message || 'No message from the migration service.',
        quotesText: g.quotes.slice(0, 4).join(', ') + (g.quotes.length > 4 ? ' and ' + (g.quotes.length - 4) + ' more' : '')
    }));
}

// UI only: where the jobs of a batch are, stage by stage (Queued ... Loading, Migrated, Repriced)
const PIPE_STAGES = ['Queued', 'Extracting', 'Validating', 'Transforming', 'Loading'];
function batchPipeline(jobs, isReprice) {
    const list = (jobs || []).filter((j) => j.Status__c !== 'Failed' && j.Status__c !== 'Dispatch Failed');
    const rank = (j) => {
        const i = PIPE_STAGES.indexOf(j.Status__c);
        if (i > -1) {
            return i;
        }
        if (j.Status__c === 'Succeeded') {
            return j.Reprice_Status__c === 'Succeeded' ? 6 : 5;
        }
        return 0;
    };
    const labels = isReprice ? ['Migrated', 'Repriced'] : [...PIPE_STAGES, 'Migrated', 'Repriced'];
    const offset = isReprice ? 5 : 0;
    return labels.map((label, k) => {
        const i = k + offset;
        const here = list.filter((j) => rank(j) === i).length;
        const passed = list.length > 0 && list.every((j) => rank(j) > i);
        let state = 'todo';
        if (i === 6 ? here === list.length && list.length > 0 : passed) {
            state = 'done';
        } else if (here > 0) {
            state = 'now';
        }
        return { key: label, label, count: here, showCount: here > 0, css: 'bp-step bp-step--' + state };
    });
}

// UI only: up to two initials for the account avatar
function initials(name) {
    const words = (name || '').replace(/[()]/g, '').trim().split(/\s+/).filter(Boolean);
    return ((words[0] || '?').charAt(0) + (words.length > 1 ? words[1].charAt(0) : '')).toUpperCase();
}

function seconds(from, to) {
    if (!from) {
        return null;
    }
    const end = to ? new Date(to) : new Date();
    return Math.max(0, Math.round((end - new Date(from)) / 1000));
}

function mmss(sec) {
    if (sec === null || sec === undefined) {
        return '-';
    }
    const m = Math.floor(sec / 60);
    const r = sec % 60;
    return m + 'm ' + (r < 10 ? '0' : '') + r + 's';
}

export default class MigrationConsole extends LightningElement {
    quoteColumns = QUOTE_COLUMNS;
    jobColumns = JOB_COLUMNS;
    quotes = [];
    selectedIds = [];
    selectedByAccount = {};    // account key -> selected quote Ids of that section (Phase 40)
    openKeys = {};             // account key -> true/false once toggled; sections start collapsed (a lone account opens)
    showJobs = false;          // UI only: batch job table is hidden until asked for
    activeView = 'quotes';
    contractsOpened = false;
    productsOpened = false;
    searchTerm = '';           // UI only: search box over the loaded quotes
    nowTick = 0;               // UI only: 1 s clock for the live batch mode (elapsed time, countdown)
    lastPollAt = 0;            // UI only: when the last status poll started
    uiTicker;                  // UI only: the 1 s clock
    justFinished = false;      // UI only: the hero shows a check for a few seconds after a batch finishes
    wasLive = false;
    accountId = null;          // Account lookup: null = every account
    quoteStatus = '';          // Phase 40 (D-164): CPQ quote status (SBQQ__Status__c); '' = all
    quoteStatusOptions = [{ label: 'All', value: '' }];
    statusTab = 'all';         // Phase 40 (D-163): Pending / Successful / Failed / All
    testCasesOnly = true;      // showcase catalog first (docs/TEST-CASES.md); switch off to see every quote
    batch;
    jobs = [];
    busy = false;
    wiredQuotes;
    timer;
    pollsAfterMigration = 0;

    // Quote Status filter: the values of the SBQQ__Status__c picklist (default record type)
    @wire(getObjectInfo, { objectApiName: QUOTE_OBJECT })
    quoteInfo;

    @wire(getPicklistValues, { recordTypeId: '$quoteInfo.data.defaultRecordTypeId', fieldApiName: QUOTE_STATUS_FIELD })
    wiredQuoteStatuses({ data, error }) {
        if (data) {
            this.quoteStatusOptions = [{ label: 'All', value: '' }, ...data.values.map((v) => ({ label: v.label, value: v.value }))];
        } else if (error) {
            this.toastError(error);
        }
    }

    // the quote status filters in Apex (statusFilter, blank = all); the status tabs filter here, so every tab can
    // show its count, and getQuotes lists every migration and reprice status
    @wire(getQuotes, { statusFilter: '$quoteStatus', accountId: '$accountId', migrationFilter: 'All', repriceFilter: 'All',
        testCasesOnly: '$testCasesOnly' })
    wiredGetQuotes(result) {
        this.wiredQuotes = result;
        if (result.data) {
            this.quotes = result.data.map((q) => ({
                ...q,
                url: '/' + q.id,
                rcaUrl: q.rcaQuoteId ? '/' + q.rcaQuoteId : null,
                rcaLabel: q.rcaQuoteNumber || q.rcaQuoteName,
                statusTab: statusTabOf(q)
            }));
        } else if (result.error) {
            this.toastError(result.error);
        }
    }

    get hasBatch() {
        return !!this.batch;
    }

    get isReprice() {
        return !!this.batch && this.batch.Type__c === 'Reprice';
    }

    get isMigrationBatch() {
        return !!this.batch && this.batch.Type__c !== 'Reprice';
    }

    get batchTitle() {
        return (this.isReprice ? 'Reprice batch ' : 'Migration batch ') + this.batch.Name;
    }

    get batchStatusLabel() {
        return this.isReprice ? (this.batch.Reprice_Status__c || 'Waiting') : this.batch.Status__c;
    }

    get batchStatusClass() {
        return batchBadge(this.isReprice ? this.batch.Reprice_Status__c : this.batch.Status__c);
    }

    // metric tiles of the batch panel
    get batchMetrics() {
        const b = this.batch;
        if (this.isReprice) {
            return [
                { id: 'total', tone: 'jobs', label: 'Quotes', value: b.Total_Jobs__c || 0 },
                { id: 'repriced', tone: 'repriced', label: 'Repriced', value: b.Repriced_Jobs__c || 0 },
                { id: 'failed', tone: 'failed', label: 'Reprice failed', value: b.Reprice_Failed_Jobs__c || 0 }
            ];
        }
        return [
            { id: 'total', tone: 'jobs', label: 'Jobs', value: b.Total_Jobs__c || 0 },
            { id: 'succeeded', tone: 'success', label: 'Migrated', value: b.Succeeded_Jobs__c || 0 },
            { id: 'repriced', tone: 'repriced', label: 'Repriced', value: b.Repriced_Jobs__c || 0 },
            { id: 'failed', tone: 'failed', label: 'Failed', value: (b.Failed_Jobs__c || 0) + (b.Reprice_Failed_Jobs__c || 0) }
        ];
    }

    get statusTabs() {
        return STATUS_TABS.map((t) => {
            const selected = t.value === this.statusTab;
            const count = t.value === 'all' ? this.quotes.length : this.quotes.filter((q) => q.statusTab === t.value).length;
            let css = 'mc-metric';
            if (selected) {
                css += ' mc-metric--on';
            }
            if (t.value === 'failed' && count > 0) {
                css += ' mc-metric--alert';
            }
            return {
                ...t,
                tone: TAB_TONE[t.value],
                count,
                selected,
                ariaSelected: selected ? 'true' : 'false',
                tabIndex: selected ? '0' : '-1',
                css
            };
        });
    }

    // overview progress: quotes that are migrated and repriced, out of the quotes in the current filters
    get overallProgress() {
        if (!this.quotes.length) {
            return 0;
        }
        return Math.round((this.quotes.filter((q) => q.statusTab === 'success').length / this.quotes.length) * 100);
    }

    get overallLabel() {
        const done = this.quotes.filter((q) => q.statusTab === 'success').length;
        return done + ' of ' + this.quotes.length + ' quotes in the current filters are done';
    }

    get listHeading() {
        const tab = STATUS_TABS.find((t) => t.value === this.statusTab);
        return (this.statusTab === 'all' ? 'All quotes' : tab.label + ' quotes') + ' by account';
    }

    get visibleQuotes() {
        const byTab = this.statusTab === 'all' ? this.quotes : this.quotes.filter((q) => q.statusTab === this.statusTab);
        const term = (this.searchTerm || '').trim().toLowerCase();
        if (!term) {
            return byTab;
        }
        // UI only: search box, matched in the browser on quote number, test case, account and RCA quote number
        return byTab.filter((q) => [q.name, q.testCase, q.accountName, q.rcaLabel]
            .some((v) => v && String(v).toLowerCase().includes(term)));
    }

    // one collapsible section per account, ordered by account name; quotes keep the Apex order inside
    get groups() {
        const byAccount = new Map();
        this.visibleQuotes.forEach((q) => {
            const key = accountKey(q);
            if (!byAccount.has(key)) {
                byAccount.set(key, []);
            }
            byAccount.get(key).push(q);
        });
        const keys = [...byAccount.keys()].sort((a, b) => a.localeCompare(b));
        return keys.map((key) => {
            const rows = byAccount.get(key);
            // collapsed until opened, so a long list reads as one line per account; a lone account opens by itself
            const open = key in this.openKeys ? this.openKeys[key] : keys.length === 1;
            const selected = this.selectedByAccount[key] || [];
            const passed = passedCount(rows);
            const failed = failedCount(rows);
            return {
                key,
                rows,
                open,
                ariaExpanded: open ? 'true' : 'false',
                selected,
                count: rows.length + (rows.length === 1 ? ' quote' : ' quotes'),
                selectedText: selected.length ? selected.length + ' selected' : '',
                passedText: passed ? passed + ' passed' : '',
                failedText: failed ? failed + ' failed' : '',
                toggleLabel: (open ? 'Collapse ' : 'Expand ') + key,
                initials: initials(key),
                summary: doneSummary(rows),
                cardClass: 'mc-card' + (open ? ' mc-card--open' : ''),
                icon: open ? 'utility:chevrondown' : 'utility:chevronright'
            };
        });
    }

    get hasGroups() {
        return this.groups.length > 0;
    }

    get quoteCount() {
        const groups = this.groups;
        const shown = groups.reduce((n, g) => n + g.rows.length, 0);
        return shown + (shown === 1 ? ' quote in ' : ' quotes in ') + groups.length
            + (groups.length === 1 ? ' account · ' : ' accounts · ') + this.selectedIds.length + ' selected';
    }

    get progress() {
        if (!this.batch || !this.batch.Total_Jobs__c) {
            return 0;
        }
        const done = (this.batch.Succeeded_Jobs__c || 0) + (this.batch.Failed_Jobs__c || 0);
        return Math.round((done / this.batch.Total_Jobs__c) * 100);
    }

    get repriceProgress() {
        const b = this.batch;
        if (!b || !b.Succeeded_Jobs__c) {
            return 0;
        }
        const done = (b.Repriced_Jobs__c || 0) + (b.Reprice_Failed_Jobs__c || 0);
        return Math.min(100, Math.round((done / b.Succeeded_Jobs__c) * 100));
    }

    get repriceLabel() {
        const b = this.batch;
        if (!b) {
            return '';
        }
        const st = b.Reprice_Status__c || (TERMINAL.includes(b.Status__c) ? 'Starting' : 'Waiting for migration');
        return st + ' (' + (b.Repriced_Jobs__c || 0) + ' repriced, ' + (b.Reprice_Failed_Jobs__c || 0) + ' failed of '
            + (b.Succeeded_Jobs__c || 0) + (this.isReprice ? ' selected)' : ' migrated)');
    }

    get timings() {
        const b = this.batch;
        if (!b) {
            return '';
        }
        const reprice = seconds(b.Reprice_Started_At__c, b.Reprice_Completed_At__c);
        if (this.isReprice) {
            return 'Reprice ' + mmss(reprice);
        }
        const migration = seconds(b.Submitted_At__c, b.Completed_At__c);
        const total = b.Reprice_Completed_At__c ? seconds(b.Submitted_At__c, b.Reprice_Completed_At__c) : null;
        return 'Migration ' + mmss(migration) + ' | Reprice ' + mmss(reprice) + ' | Total ' + mmss(total);
    }

    get canRetry() {
        return !this.busy && this.batch && TERMINAL.includes(this.batch.Status__c) && (this.batch.Failed_Jobs__c || 0) > 0;
    }

    get migrateDisabled() {
        return this.busy;
    }

    // each account section has its own table: replace that account's selection, keep the others
    handleRowSelection(event) {
        const key = event.target.dataset.key;
        this.selectedByAccount = { ...this.selectedByAccount, [key]: event.detail.selectedRows.map((r) => r.id) };
        this.selectedIds = Object.values(this.selectedByAccount).flat();
    }

    // Phase 40 (D-162): the eye icon opens the quote's lines; the selection is not touched
    handleRowAction(event) {
        const row = event.detail.row;
        if (event.detail.action.name === 'view_lines') {
            QuoteLinesModal.open({ size: 'large', label: 'Quote lines', description: 'CPQ quote lines',
                quoteId: row.id, quoteName: row.name, testCase: row.testCase });
        }
    }

    // Account lookup: searches every account; getQuotes then lists only that account's quotes (its accountId parameter)
    handleAccountChange(event) {
        this.accountId = event.detail.recordId || null;
        this.clearSelection();
    }

    handleToggleSection(event) {
        const key = event.currentTarget.dataset.key;
        const open = this.groups.find((g) => g.key === key).open;
        this.openKeys = { ...this.openKeys, [key]: !open };
    }

    // UI only: show or hide the job table of the batch panel
    handleToggleJobs() {
        this.showJobs = !this.showJobs;
    }

    get jobsExpanded() {
        return this.showJobs ? 'true' : 'false';
    }

    get jobsToggleLabel() {
        return (this.showJobs ? 'Hide' : 'Show') + ' job details (' + this.jobs.length + ')';
    }

    // ------------------------------------------------------------------ UI only: live batch mode
    // A 1 s clock runs while a batch is being polled (busy): it ticks the elapsed time and the countdown to the next poll,
    // and when the batch is done the hero shows a check for a few seconds. It never calls the server.
    renderedCallback() {
        if (this.busy && !this.uiTicker) {
            this.wasLive = true;
            this.nowTick = Date.now();
            // eslint-disable-next-line @lwc/lwc/no-async-operation
            this.uiTicker = setInterval(() => this.tick(), 1000);
        }
    }

    tick() {
        this.nowTick = Date.now();
        if (!this.busy) {
            this.stopUiTicker();
            if (this.wasLive) {
                this.wasLive = false;
                this.justFinished = true;
                // eslint-disable-next-line @lwc/lwc/no-async-operation
                setTimeout(() => { this.justFinished = false; }, 4000);
            }
        }
    }

    stopUiTicker() {
        if (this.uiTicker) {
            clearInterval(this.uiTicker);
            this.uiTicker = null;
        }
    }

    get isLive() {
        return this.busy && this.hasBatch;
    }

    get heroClass() {
        return 'mc-hero' + (this.isLive ? ' mc-hero--live' : '') + (this.justFinished ? ' mc-hero--done' : '');
    }

    get nextPollIn() {
        if (!this.lastPollAt) {
            return POLL_MS / 1000;
        }
        return Math.max(0, Math.ceil((POLL_MS - ((this.nowTick || Date.now()) - this.lastPollAt)) / 1000));
    }

    get liveLabel() {
        const n = this.nextPollIn;
        return n > 0 ? 'Live · next refresh in ' + n + 's' : 'Live · refreshing…';
    }

    get liveBarPercent() {
        return 100 * Math.max(0, Math.min(1, this.nextPollIn / (POLL_MS / 1000)));
    }

    // the timings read the clock, so they tick every second while live
    get liveTimings() {
        // eslint-disable-next-line no-unused-expressions
        this.nowTick;
        return this.timings;
    }

    get batchSteps() {
        return batchPipeline(this.jobs, this.isReprice);
    }

    // ------------------------------------------------------------------ UI only: failure insights
    get failureGroups() {
        return failureGroups(this.jobs);
    }

    // the Retry button sits in the insights card when there is one, else in the batch header
    get showHeaderRetry() {
        return this.canRetry && !this.hasFailures;
    }

    get hasFailures() {
        return this.failureGroups.length > 0;
    }

    get failureTotal() {
        const n = this.failureGroups.reduce((s, g) => s + g.count, 0);
        const kinds = this.failureGroups.length;
        return n + (n === 1 ? ' quote failed' : ' quotes failed') + ' · ' + kinds + (kinds === 1 ? ' reason' : ' reasons');
    }

    // ------------------------------------------------------------------ UI only: selection tray
    get hasSelection() {
        return this.selectedIds.length > 0;
    }

    get trayText() {
        const n = this.selectedIds.length;
        const accounts = Object.values(this.selectedByAccount).filter((ids) => ids && ids.length).length;
        return n + (n === 1 ? ' quote' : ' quotes') + ' selected across ' + accounts + (accounts === 1 ? ' account' : ' accounts');
    }

    handleClearSelection() {
        this.clearSelection();
    }

    // ------------------------------------------------------------------ UI only: search
    handleSearch(event) {
        this.searchTerm = event.target.value;
    }

    get hasSearch() {
        return !!(this.searchTerm || '').trim();
    }

    handleClearSearch() {
        this.searchTerm = '';
    }

    // UI only: view switch in the header.
    get views() {
        return VIEWS.map((v) => {
            const on = v.value === this.activeView;
            return {
                ...v,
                ariaSelected: on ? 'true' : 'false',
                css: 'mc-switch__btn' + (on ? ' mc-switch__btn--on' : '')
            };
        });
    }

    get quotesViewClass() {
        return this.activeView === 'quotes' ? '' : 'slds-hide';
    }

    get contractsViewClass() {
        return this.activeView === 'contracts' ? '' : 'slds-hide';
    }

    get productsViewClass() {
        return this.activeView === 'products' ? '' : 'slds-hide';
    }

    handleView(event) {
        this.activeView = event.currentTarget.dataset.view;
        if (this.activeView === 'contracts') {
            this.contractsOpened = true;
        } else if (this.activeView === 'products') {
            this.productsOpened = true;
        }
    }

    handleExpandAll() {
        const all = {};
        this.groups.forEach((g) => { all[g.key] = true; });
        this.openKeys = all;
    }

    handleCollapseAll() {
        const none = {};
        this.groups.forEach((g) => { none[g.key] = false; });
        this.openKeys = none;
    }

    handleTestCasesOnly(event) {
        this.testCasesOnly = event.target.checked;
        this.clearSelection();
    }

    handleQuoteStatus(event) {
        this.quoteStatus = event.detail.value;
        this.clearSelection();
    }

    handleStatusTab(event) {
        const tab = event.currentTarget.dataset.tab;
        if (tab !== this.statusTab) {
            this.statusTab = tab;
            this.clearSelection();
        }
    }

    // arrow keys move between the status tabs (tablist pattern)
    handleStatusTabKey(event) {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (!step) {
            return;
        }
        event.preventDefault();
        const i = STATUS_TABS.findIndex((t) => t.value === this.statusTab);
        this.statusTab = STATUS_TABS[(i + step + STATUS_TABS.length) % STATUS_TABS.length].value;
        this.clearSelection();
        Promise.resolve().then(() => {
            const next = this.template.querySelector('button[data-tab="' + this.statusTab + '"]');
            if (next) {
                next.focus();
            }
        });
    }

    clearSelection() {
        this.selectedIds = [];
        this.selectedByAccount = {};
    }

    async handleReprice() {
        this.busy = true;
        try {
            const batchId = await startReprice({ cpqQuoteIds: this.selectedIds });
            this.toast('Reprice started', this.selectedIds.length + ' quotes sent to the migration service for repricing.', 'success');
            this.startPolling(batchId);
        } catch (error) {
            this.toastError(error);
            this.busy = false;
        }
    }

    async handleMigrate() {
        this.busy = true;
        try {
            // Phase 44 (D-213): with automation control on, confirm what will be switched off first
            if (!(await confirmAutomation('Migrate'))) {
                this.busy = false;
                return;
            }
            const batchId = await startMigration({ cpqQuoteIds: this.selectedIds });
            this.toast('Migration started', 'Batch created and sent to the migration service.', 'success');
            this.startPolling(batchId);
        } catch (error) {
            this.toastError(error);
            this.busy = false;
        }
    }

    async handleRetry() {
        this.busy = true;
        try {
            if (!(await confirmAutomation('Retry'))) {
                this.busy = false;
                return;
            }
            const batchId = await retryFailed({ batchId: this.batch.Id });
            this.toast('Retry started', 'Failed jobs moved to a new batch.', 'success');
            this.startPolling(batchId);
        } catch (error) {
            this.toastError(error);
            this.busy = false;
        }
    }

    // Phase 36: the CPQ -> RCA field mapping, per migration and object (read-only)
    handleReviewMapping() {
        MappingReviewModal.open({ size: 'full', label: 'Review mapping', description: 'CPQ to RCA field mapping' });
    }

    // Phase 44: scope objects, preview of what is switched off, how to exclude one automation
    handleAutomationSettings() {
        AutomationSettingsModal.open({ size: 'large', label: 'Automation settings', description: 'Automation switched off during migrations' });
    }

    handleRefresh() {
        refreshApex(this.wiredQuotes);
    }

    startPolling(batchId) {
        this.stopPolling();
        this.pollsAfterMigration = 0;
        this.poll(batchId);
        // eslint-disable-next-line @lwc/lwc/no-async-operation
        this.timer = setInterval(() => this.poll(batchId), POLL_MS);
    }

    async poll(batchId) {
        this.lastPollAt = Date.now();   // UI only: drives the "next refresh in" countdown
        try {
            const status = await getBatchStatus({ batchId });
            this.batch = status.batch;
            this.jobs = status.jobs.map((j) => ({ ...j, cpqQuoteName: j.CPQ_Quote__r ? j.CPQ_Quote__r.Name : j.CPQ_Quote__c,
                testCase: j.CPQ_Quote__r ? j.CPQ_Quote__r.Migration_Test_Case__c : null }));
            if (this.isFinished()) {
                this.stopPolling();
                this.busy = false;
                refreshApex(this.wiredQuotes);
            }
        } catch (error) {
            this.stopPolling();
            this.busy = false;
            this.toastError(error);
        }
    }

    // done when the migration is final AND the reprice is final (or will never run)
    isFinished() {
        const b = this.batch;
        if (!TERMINAL.includes(b.Status__c)) {
            return false;
        }
        if (b.Status__c === 'Dispatch Failed' || REPRICE_TERMINAL.includes(b.Reprice_Status__c)) {
            return true;
        }
        if (!b.Reprice_Status__c || b.Reprice_Status__c === 'Not Started') {
            this.pollsAfterMigration += 1;
            if (this.pollsAfterMigration > REPRICE_WAIT_POLLS) {
                this.toast('Reprice not started', 'No reprice was reported for this batch by the migration service.', 'warning');
                return true;
            }
        }
        return false;
    }

    stopPolling() {
        if (this.timer) {
            clearInterval(this.timer);
            this.timer = null;
        }
    }

    disconnectedCallback() {
        this.stopPolling();
        this.stopUiTicker();
    }

    toastError(error) {
        const message = (error && error.body && error.body.message) || (error && error.message) || 'Unknown error';
        this.toast('Error', message, 'error');
    }

    toast(title, message, variant) {
        this.dispatchEvent(new ShowToastEvent({ title, message, variant }));
    }
}
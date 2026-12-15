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

const POLL_MS = 5000;
const TERMINAL = ['Dispatch Failed', 'Completed', 'Completed With Errors'];
const REPRICE_TERMINAL = ['Completed', 'Completed With Errors', 'Skipped'];
const REPRICE_WAIT_POLLS = 24;   // stop waiting for a reprice that never starts (e.g. an old service) after ~2 min

// Phase 40 (D-163): every quote is in exactly one status tab besides All, from its job's two statuses
const STATUS_TABS = [
    { value: 'pending', label: 'Pending' },
    { value: 'success', label: 'Successful' },
    { value: 'failed', label: 'Failed' },
    { value: 'all', label: 'All' }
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
    { label: 'RCA Quote', fieldName: 'rcaUrl', type: 'url', typeAttributes: { label: { fieldName: 'rcaQuoteName' }, target: '_blank' } }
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

// header badges of one account section: how its migration is going, from the rows already loaded
function statusBadges(rows) {
    const count = (test) => rows.filter(test).length;
    return [
        { key: 'ok', label: 'Succeeded', css: 'slds-theme_success', n: count((q) => q.migrationStatus === 'Succeeded') },
        { key: 'ko', label: 'Failed', css: 'slds-theme_error', n: count((q) => q.migrationStatus === 'Failed') },
        { key: 'run', label: 'In progress', css: 'slds-theme_warning', n: count((q) => IN_PROGRESS.includes(q.migrationStatus)) },
        { key: 'none', label: 'Not migrated', css: '', n: count((q) => !q.migrationStatus) },
        { key: 'rp', label: 'Repriced', css: 'slds-badge_inverse', n: count((q) => q.repriceStatus === 'Succeeded') },
        { key: 'rpko', label: 'Reprice failed', css: 'slds-theme_error', n: count((q) => q.repriceStatus === 'Failed') }
    ].filter((b) => b.n > 0).map((b) => ({ ...b, text: b.label + ' ' + b.n, css: 'slds-m-left_xx-small ' + b.css }));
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
    collapsedKeys = {};        // account key -> true when its section is collapsed; all open on load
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
        return (this.isReprice ? 'Reprice batch ' : 'Batch ') + this.batch.Name;
    }

    get statusTabs() {
        return STATUS_TABS.map((t) => {
            const selected = t.value === this.statusTab;
            return {
                ...t,
                count: t.value === 'all' ? this.quotes.length : this.quotes.filter((q) => q.statusTab === t.value).length,
                selected,
                ariaSelected: selected ? 'true' : 'false',
                tabIndex: selected ? '0' : '-1',
                css: 'status-tab' + (selected ? ' status-tab_selected' : '')
            };
        });
    }

    get visibleQuotes() {
        return this.statusTab === 'all' ? this.quotes : this.quotes.filter((q) => q.statusTab === this.statusTab);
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
        return [...byAccount.keys()].sort((a, b) => a.localeCompare(b)).map((key) => {
            const rows = byAccount.get(key);
            const open = !this.collapsedKeys[key];
            const selected = this.selectedByAccount[key] || [];
            return {
                key,
                rows,
                open,
                ariaExpanded: open ? 'true' : 'false',
                selected,
                title: key + ' (' + rows.length + (rows.length === 1 ? ' quote)' : ' quotes)'),
                selectedText: selected.length ? selected.length + ' selected' : '',
                badges: statusBadges(rows),
                sectionClass: 'slds-section' + (open ? ' slds-is-open' : ''),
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
        return shown + ' quotes in ' + groups.length + (groups.length === 1 ? ' account, ' : ' accounts, ')
            + this.selectedIds.length + ' selected';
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
        this.collapsedKeys = { ...this.collapsedKeys, [key]: !this.collapsedKeys[key] };
    }

    handleExpandAll() {
        this.collapsedKeys = {};
    }

    handleCollapseAll() {
        const all = {};
        this.groups.forEach((g) => { all[g.key] = true; });
        this.collapsedKeys = all;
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
        MappingReviewModal.open({ size: 'full', description: 'CPQ to RCA field mapping' });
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
    }

    toastError(error) {
        const message = (error && error.body && error.body.message) || (error && error.message) || 'Unknown error';
        this.toast('Error', message, 'error');
    }

    toast(title, message, variant) {
        this.dispatchEvent(new ShowToastEvent({ title, message, variant }));
    }
}

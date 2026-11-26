// Migration Console: basic version (DECISIONS D-44). Filters and "Delete migrated quote" come later.
// Phase 16: after the migration the service reprices the batch; polling continues until the reprice is done.
import { LightningElement, wire } from 'lwc';
import { ShowToastEvent } from 'lightning/platformShowToastEvent';
import { refreshApex } from '@salesforce/apex';
import getQuotes from '@salesforce/apex/MigrationConsoleController.getQuotes';
import startMigration from '@salesforce/apex/MigrationConsoleController.startMigration';
import getBatchStatus from '@salesforce/apex/MigrationConsoleController.getBatchStatus';
import retryFailed from '@salesforce/apex/MigrationConsoleController.retryFailed';

const POLL_MS = 5000;
const TERMINAL = ['Dispatch Failed', 'Completed', 'Completed With Errors'];
const REPRICE_TERMINAL = ['Completed', 'Completed With Errors', 'Skipped'];
const REPRICE_WAIT_POLLS = 24;   // stop waiting for a reprice that never starts (e.g. an old service) after ~2 min

const QUOTE_COLUMNS = [
    { label: 'CPQ Quote', fieldName: 'url', type: 'url', typeAttributes: { label: { fieldName: 'name' }, target: '_blank' } },
    { label: 'Account', fieldName: 'accountName' },
    { label: 'Status', fieldName: 'status' },
    { label: 'Net Amount', fieldName: 'netAmount', type: 'currency' },
    { label: 'Lines', fieldName: 'lineCount', type: 'number' },
    { label: 'Migration Status', fieldName: 'migrationStatus' },
    { label: 'Reprice Status', fieldName: 'repriceStatus' },
    { label: 'RCA Quote', fieldName: 'rcaUrl', type: 'url', typeAttributes: { label: { fieldName: 'rcaQuoteId' }, target: '_blank' } }
];

const JOB_COLUMNS = [
    { label: 'Job', fieldName: 'Name' },
    { label: 'CPQ Quote', fieldName: 'cpqQuoteName' },
    { label: 'Status', fieldName: 'Status__c' },
    { label: 'Error Code', fieldName: 'Error_Code__c' },
    { label: 'Error Message', fieldName: 'Error_Message__c', wrapText: true },
    { label: 'Attempt', fieldName: 'Attempt__c', type: 'number' },
    { label: 'Reprice Status', fieldName: 'Reprice_Status__c' },
    { label: 'Reprice Error', fieldName: 'Reprice_Error__c', wrapText: true }
];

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
    batch;
    jobs = [];
    busy = false;
    wiredQuotes;
    timer;
    pollsAfterMigration = 0;

    @wire(getQuotes, { statusFilter: null, accountId: null, migrationFilter: 'All' })
    wiredGetQuotes(result) {
        this.wiredQuotes = result;
        if (result.data) {
            this.quotes = result.data.map((q) => ({
                ...q,
                url: '/' + q.id,
                rcaUrl: q.rcaQuoteId ? '/' + q.rcaQuoteId : null
            }));
        } else if (result.error) {
            this.toastError(result.error);
        }
    }

    get hasBatch() {
        return !!this.batch;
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
            + (b.Succeeded_Jobs__c || 0) + ' migrated)';
    }

    get timings() {
        const b = this.batch;
        if (!b) {
            return '';
        }
        const migration = seconds(b.Submitted_At__c, b.Completed_At__c);
        const reprice = seconds(b.Reprice_Started_At__c, b.Reprice_Completed_At__c);
        const total = b.Reprice_Completed_At__c ? seconds(b.Submitted_At__c, b.Reprice_Completed_At__c) : null;
        return 'Migration ' + mmss(migration) + ' | Reprice ' + mmss(reprice) + ' | Total ' + mmss(total);
    }

    get canRetry() {
        return !this.busy && this.batch && TERMINAL.includes(this.batch.Status__c) && (this.batch.Failed_Jobs__c || 0) > 0;
    }

    get migrateDisabled() {
        return this.busy;
    }

    handleRowSelection(event) {
        this.selectedIds = event.detail.selectedRows.map((r) => r.id);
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
            this.jobs = status.jobs.map((j) => ({ ...j, cpqQuoteName: j.CPQ_Quote__r ? j.CPQ_Quote__r.Name : j.CPQ_Quote__c }));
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
        if (!b.Reprice_Status__c) {
            this.pollsAfterMigration += 1;
            if (this.pollsAfterMigration > REPRICE_WAIT_POLLS) {
                this.toast('Reprice not started', 'The migration is done, but no reprice was reported for this batch.', 'warning');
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

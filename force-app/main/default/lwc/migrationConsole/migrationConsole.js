// Migration Console: basic version (DECISIONS D-44). Filters and "Delete migrated quote" come later.
import { LightningElement, wire } from 'lwc';
import { ShowToastEvent } from 'lightning/platformShowToastEvent';
import { refreshApex } from '@salesforce/apex';
import getQuotes from '@salesforce/apex/MigrationConsoleController.getQuotes';
import startMigration from '@salesforce/apex/MigrationConsoleController.startMigration';
import getBatchStatus from '@salesforce/apex/MigrationConsoleController.getBatchStatus';
import retryFailed from '@salesforce/apex/MigrationConsoleController.retryFailed';

const POLL_MS = 5000;
const TERMINAL = ['Dispatch Failed', 'Completed', 'Completed With Errors'];

const QUOTE_COLUMNS = [
    { label: 'CPQ Quote', fieldName: 'url', type: 'url', typeAttributes: { label: { fieldName: 'name' }, target: '_blank' } },
    { label: 'Account', fieldName: 'accountName' },
    { label: 'Status', fieldName: 'status' },
    { label: 'Net Amount', fieldName: 'netAmount', type: 'currency' },
    { label: 'Lines', fieldName: 'lineCount', type: 'number' },
    { label: 'Migration Status', fieldName: 'migrationStatus' },
    { label: 'RCA Quote', fieldName: 'rcaUrl', type: 'url', typeAttributes: { label: { fieldName: 'rcaQuoteId' }, target: '_blank' } }
];

const JOB_COLUMNS = [
    { label: 'Job', fieldName: 'Name' },
    { label: 'CPQ Quote', fieldName: 'cpqQuoteName' },
    { label: 'Status', fieldName: 'Status__c' },
    { label: 'Error Code', fieldName: 'Error_Code__c' },
    { label: 'Error Message', fieldName: 'Error_Message__c', wrapText: true },
    { label: 'Attempt', fieldName: 'Attempt__c', type: 'number' }
];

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
        this.poll(batchId);
        // eslint-disable-next-line @lwc/lwc/no-async-operation
        this.timer = setInterval(() => this.poll(batchId), POLL_MS);
    }

    async poll(batchId) {
        try {
            const status = await getBatchStatus({ batchId });
            this.batch = status.batch;
            this.jobs = status.jobs.map((j) => ({ ...j, cpqQuoteName: j.CPQ_Quote__r ? j.CPQ_Quote__r.Name : j.CPQ_Quote__c }));
            if (TERMINAL.includes(this.batch.Status__c)) {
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

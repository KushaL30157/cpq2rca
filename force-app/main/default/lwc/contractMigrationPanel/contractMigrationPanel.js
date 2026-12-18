// Contracts tab of the Migration Console (Phase 29). Own selection, filter, batch and polling; it never waits for a
// reprice (contract batches are never repriced). Server side: ContractMigrationController (Phase 25).
import { LightningElement, wire } from 'lwc';
import { ShowToastEvent } from 'lightning/platformShowToastEvent';
import { refreshApex } from '@salesforce/apex';
import getContracts from '@salesforce/apex/ContractMigrationController.getContracts';
import startContractMigration from '@salesforce/apex/ContractMigrationController.startContractMigration';
import getContractBatchStatus from '@salesforce/apex/ContractMigrationController.getContractBatchStatus';
import retryContractFailed from '@salesforce/apex/ContractMigrationController.retryContractFailed';
import getFilterOptions from '@salesforce/apex/MigrationConsoleController.getFilterOptions';
import ContractFamilyModal from 'c/contractFamilyModal';
import { confirmAutomation } from 'c/automationGate';

const POLL_MS = 5000;
const MAX_SELECTED = 20;
const TERMINAL = ['Dispatch Failed', 'Completed', 'Completed With Errors'];

const toOptions = (values) => (values || []).map((v) => ({ label: v, value: v }));
const link = (id) => (id ? '/' + id : null);

const CONTRACT_COLUMNS = [
    // Phase 38 (D-157): opens the contract's family (original sale, amendments, drafts) in a pop-up
    { type: 'button-icon', fixedWidth: 44, typeAttributes: { iconName: 'utility:hierarchy', name: 'view_family',
        title: 'View family', alternativeText: 'View family', variant: 'bare' } },
    { label: 'Test Case', fieldName: 'testCase', initialWidth: 300 },
    { label: 'CPQ Contract', fieldName: 'url', type: 'url', typeAttributes: { label: { fieldName: 'contractNumber' }, target: '_blank' } },
    { label: 'Account', fieldName: 'accountName' },
    { label: 'Start', fieldName: 'startDate', type: 'date-local' },
    { label: 'End', fieldName: 'endDate', type: 'date-local' },
    { label: 'Migration Status', fieldName: 'migrationStatus' },
    { label: 'Stage', fieldName: 'stage' },
    { label: 'Reason', fieldName: 'errorCode' },
];

const JOB_COLUMNS = [
    { label: 'Job', fieldName: 'Name' },
    { label: 'Test Case', fieldName: 'testCase' },
    { label: 'CPQ Contract', fieldName: 'cpqUrl', type: 'url', typeAttributes: { label: { fieldName: 'cpqNumber' }, target: '_blank' } },
    { label: 'Status', fieldName: 'Status__c' },
    { label: 'Stage', fieldName: 'Stage__c' },
    { label: 'Reason', fieldName: 'Error_Code__c' },
    { label: 'Message', fieldName: 'Error_Message__c', wrapText: true },
    { label: 'RCA Contract', fieldName: 'rcaUrl', type: 'url', typeAttributes: { label: { fieldName: 'rcaNumber' }, target: '_blank' } },
    { label: 'Orders', fieldName: 'Order_Count__c', type: 'number' },
    { label: 'Assets', fieldName: 'Asset_Count__c', type: 'number' },
    { label: 'Amount Variance', fieldName: 'Amount_Variance__c', type: 'number', typeAttributes: { minimumFractionDigits: 2 } },
    { label: 'Attempt', fieldName: 'Attempt__c', type: 'number' }
];

export default class ContractMigrationPanel extends LightningElement {
    contractColumns = CONTRACT_COLUMNS;
    jobColumns = JOB_COLUMNS;
    maxSelected = MAX_SELECTED;
    contracts = [];
    selectedIds = [];
    selectedRowKeys = [];
    migrationFilter = 'All';
    testCasesOnly = true;      // showcase catalog first (docs/TEST-CASES.md); switch off to see every contract
    filterOptions = toOptions(['All']);
    batch;
    jobs = [];
    busy = false;
    wiredContracts;
    timer;
    polling = false;
    activeBatchId;

    @wire(getFilterOptions)
    wiredFilterOptions({ data, error }) {
        if (data) {
            this.filterOptions = toOptions(data.migration);
        } else if (error) {
            this.toastError(error);
        }
    }

    @wire(getContracts, { accountId: null, migrationFilter: '$migrationFilter', testCasesOnly: '$testCasesOnly' })
    wiredGetContracts(result) {
        this.wiredContracts = result;
        if (result.data) {
            this.contracts = result.data.map((c) => ({
                ...c,
                url: link(c.id),
                rcaUrl: link(c.rcaContractId),
                rcaLabel: c.rcaContractId ? 'Open' : null
            }));
        } else if (result.error) {
            this.toastError(result.error);
        }
    }

    get hasBatch() {
        return !!this.batch;
    }

    get contractCount() {
        return this.contracts.length + ' CPQ contracts shown, ' + this.selectedIds.length + ' selected (max ' + MAX_SELECTED + ')';
    }

    get migrateDisabled() {
        return this.busy || this.selectedIds.length === 0;
    }

    get progress() {
        const b = this.batch;
        if (!b || !b.Total_Jobs__c) {
            return 0;
        }
        return Math.round((((b.Succeeded_Jobs__c || 0) + (b.Failed_Jobs__c || 0)) / b.Total_Jobs__c) * 100);
    }

    get timing() {
        const b = this.batch;
        if (!b || !b.Submitted_At__c) {
            return '';
        }
        const end = b.Completed_At__c ? new Date(b.Completed_At__c) : new Date();
        const sec = Math.max(0, Math.round((end - new Date(b.Submitted_At__c)) / 1000));
        return 'Elapsed ' + Math.floor(sec / 60) + 'm ' + String(sec % 60).padStart(2, '0') + 's';
    }

    get canRetry() {
        return !this.busy && this.batch && TERMINAL.includes(this.batch.Status__c) && (this.batch.Failed_Jobs__c || 0) > 0;
    }

    handleRowSelection(event) {
        this.selectedIds = event.detail.selectedRows.map((r) => r.id);
        this.selectedRowKeys = this.selectedIds;
    }

    handleRowAction(event) {
        const row = event.detail.row;
        if (event.detail.action.name === 'view_family') {
            ContractFamilyModal.open({ size: 'medium', label: 'Contract family', description: 'Contract family',
                contractId: row.id, contractNumber: row.contractNumber });
        }
    }

    handleTestCasesOnly(event) {
        this.testCasesOnly = event.target.checked;
        this.selectedIds = [];
        this.selectedRowKeys = [];
    }

    handleFilter(event) {
        this.migrationFilter = event.detail.value;
        this.selectedIds = [];
        this.selectedRowKeys = [];
    }

    handleRefresh() {
        refreshApex(this.wiredContracts);
    }

    async handleMigrate() {
        this.busy = true;
        try {
            // Phase 44 (D-213): with automation control on, confirm what will be switched off first
            if (!(await confirmAutomation('Migrate'))) {
                this.busy = false;
                return;
            }
            const batchId = await startContractMigration({ contractIds: this.selectedIds });
            this.toast('Contract migration started', this.selectedIds.length + ' contract(s) sent to the migration service.', 'success');
            this.selectedIds = [];
            this.selectedRowKeys = [];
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
            const batchId = await retryContractFailed({ batchId: this.batch.Id });
            this.toast('Retry started', 'Failed contracts moved to a new batch.', 'success');
            this.startPolling(batchId);
        } catch (error) {
            this.toastError(error);
            this.busy = false;
        }
    }

    startPolling(batchId) {
        this.stopPolling();
        this.activeBatchId = batchId;
        this.poll(batchId);
        // eslint-disable-next-line @lwc/lwc/no-async-operation
        this.timer = setInterval(() => this.poll(batchId), POLL_MS);
    }

    async poll(batchId) {
        if (this.polling) {
            return;   // the previous poll is still running: don't overlap
        }
        this.polling = true;
        try {
            const status = await getContractBatchStatus({ batchId });
            if (batchId !== this.activeBatchId) {
                return;   // a newer batch replaced this one: ignore the stale response
            }
            this.batch = status.batch;
            this.jobs = status.jobs.map((j) => ({
                ...j,
                cpqUrl: link(j.CPQ_Contract__c),
                cpqNumber: j.CPQ_Contract__r ? j.CPQ_Contract__r.ContractNumber : j.CPQ_Contract__c,
                testCase: j.CPQ_Contract__r ? j.CPQ_Contract__r.Migration_Test_Case__c : null,
                rcaUrl: link(j.RCA_Contract__c),
                rcaNumber: j.RCA_Contract__r ? j.RCA_Contract__r.ContractNumber : null
            }));
            if (TERMINAL.includes(this.batch.Status__c)) {
                this.stopPolling();
                this.busy = false;
                refreshApex(this.wiredContracts);
            }
        } catch (error) {
            this.stopPolling();
            this.busy = false;
            this.toastError(error);
        } finally {
            this.polling = false;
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

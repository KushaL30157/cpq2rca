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
const NO_ACCOUNT = '(No account)';

const STATUS_TABS = [
    { value: 'all', label: 'All contracts', note: 'Matching the filters' },
    { value: 'pending', label: 'Pending', note: 'Still to migrate' },
    { value: 'success', label: 'Successful', note: 'Migrated to RCA' },
    { value: 'failed', label: 'Failed', note: 'Need a retry' }
];
const TAB_TONE = { all: 'all', pending: 'pending', success: 'success', failed: 'failed' };

const statusTabOf = (c) => {
    if (c.migrationStatus === 'Failed') {
        return 'failed';
    }
    if (c.migrationStatus === 'Succeeded') {
        return 'success';
    }
    return 'pending';
};

const accountKey = (c) => c.accountName || NO_ACCOUNT;
const failedCount = (rows) => rows.filter((c) => c.statusTab === 'failed').length;
const passedCount = (rows) => rows.filter((c) => c.statusTab === 'success').length;
const doneSummary = (rows) => ' · ' + passedCount(rows) + ' of ' + rows.length + ' done';

const initials = (name) => {
    const words = (name || '').replace(/[()]/g, '').trim().split(/\s+/).filter(Boolean);
    return ((words[0] || '?').charAt(0) + (words.length > 1 ? words[1].charAt(0) : '')).toUpperCase();
};

const batchBadge = (status) => {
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
};

const failureGroups = (jobs) => {
    const groups = new Map();
    (jobs || []).forEach((j) => {
        if (j.Status__c !== 'Failed') {
            return;
        }
        const code = j.Error_Code__c || 'UNKNOWN_ERROR';
        if (!groups.has(code)) {
            groups.set(code, { code, count: 0, message: j.Error_Message__c, contracts: [] });
        }
        const g = groups.get(code);
        g.count += 1;
        g.message = g.message || j.Error_Message__c;
        g.contracts.push(j.cpqNumber);
    });
    return [...groups.values()].sort((x, y) => y.count - x.count).map((g) => ({
        ...g,
        key: g.code,
        countLabel: g.count + ' ×',
        message: g.message || 'No message from the migration service.',
        contractsText: g.contracts.slice(0, 4).join(', ') + (g.contracts.length > 4 ? ' and ' + (g.contracts.length - 4) + ' more' : '')
    }));
};

const PIPE_STAGES = ['Queued', 'Extracting', 'Validating', 'Transforming', 'Loading'];
const batchPipeline = (jobs) => {
    const list = (jobs || []).filter((j) => j.Status__c !== 'Failed' && j.Status__c !== 'Dispatch Failed');
    const rank = (j) => {
        const i = PIPE_STAGES.indexOf(j.Status__c);
        if (i > -1) {
            return i;
        }
        if (j.Status__c === 'Succeeded') {
            return 5;
        }
        return 0;
    };
    const labels = [...PIPE_STAGES, 'Migrated'];
    return labels.map((label, i) => {
        const here = list.filter((j) => rank(j) === i).length;
        const passed = list.length > 0 && list.every((j) => rank(j) > i);
        let state = 'todo';
        if (i === 5 ? here === list.length && list.length > 0 : passed) {
            state = 'done';
        } else if (here > 0) {
            state = 'now';
        }
        return { key: label, label, count: here, showCount: here > 0, css: 'bp-step bp-step--' + state };
    });
};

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
    selectedByAccount = {};
    openKeys = {};
    showJobs = false;
    searchTerm = '';
    accountId = null;
    statusTab = 'all';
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

    @wire(getContracts, { accountId: '$accountId', migrationFilter: '$migrationFilter', testCasesOnly: '$testCasesOnly' })
    wiredGetContracts(result) {
        this.wiredContracts = result;
        if (result.data) {
            this.contracts = result.data.map((c) => ({
                ...c,
                url: link(c.id),
                rcaUrl: link(c.rcaContractId),
                rcaLabel: c.rcaContractId ? 'Open' : null,
                statusTab: statusTabOf(c)
            }));
        } else if (result.error) {
            this.toastError(result.error);
        }
    }

    get hasBatch() {
        return !!this.batch;
    }

    get statusTabs() {
        return STATUS_TABS.map((t) => {
            const selected = t.value === this.statusTab;
            const count = t.value === 'all' ? this.contracts.length : this.contracts.filter((c) => c.statusTab === t.value).length;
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

    get overallProgress() {
        if (!this.contracts.length) {
            return 0;
        }
        return Math.round((this.contracts.filter((c) => c.statusTab === 'success').length / this.contracts.length) * 100);
    }

    get overallLabel() {
        const done = this.contracts.filter((c) => c.statusTab === 'success').length;
        return done + ' of ' + this.contracts.length + ' contracts in the current filters are done';
    }

    get listHeading() {
        const tab = STATUS_TABS.find((t) => t.value === this.statusTab);
        return (this.statusTab === 'all' ? 'All contracts' : tab.label + ' contracts') + ' by account';
    }

    get visibleContracts() {
        const byTab = this.statusTab === 'all' ? this.contracts : this.contracts.filter((c) => c.statusTab === this.statusTab);
        const term = (this.searchTerm || '').trim().toLowerCase();
        if (!term) {
            return byTab;
        }
        return byTab.filter((c) => [c.contractNumber, c.testCase, c.accountName]
            .some((v) => v && String(v).toLowerCase().includes(term)));
    }

    get groups() {
        const byAccount = new Map();
        this.visibleContracts.forEach((c) => {
            const key = accountKey(c);
            if (!byAccount.has(key)) {
                byAccount.set(key, []);
            }
            byAccount.get(key).push(c);
        });
        const keys = [...byAccount.keys()].sort((a, b) => a.localeCompare(b));
        return keys.map((key) => {
            const rows = byAccount.get(key);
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
                count: rows.length + (rows.length === 1 ? ' contract' : ' contracts'),
                selectedText: selected.length ? selected.length + ' selected' : '',
                passedText: passed ? passed + ' passed' : '',
                failedText: failed ? failed + ' failed' : '',
                toggleLabel: (open ? 'Collapse ' : 'Expand ') + key,
                initials: initials(key),
                summary: doneSummary(rows),
                cardClass: 'mc-card' + (open ? ' mc-card--open' : '')
            };
        });
    }

    get hasGroups() {
        return this.groups.length > 0;
    }

    get contractCount() {
        const groups = this.groups;
        const shown = groups.reduce((n, g) => n + g.rows.length, 0);
        return shown + (shown === 1 ? ' contract in ' : ' contracts in ') + groups.length
            + (groups.length === 1 ? ' account · ' : ' accounts · ') + this.selectedIds.length + ' selected (max ' + MAX_SELECTED + ')';
    }

    get hasSelection() {
        return this.selectedIds.length > 0;
    }

    get trayText() {
        const n = this.selectedIds.length;
        const accounts = Object.values(this.selectedByAccount).filter((ids) => ids && ids.length).length;
        return n + (n === 1 ? ' contract' : ' contracts') + ' selected across ' + accounts + (accounts === 1 ? ' account' : ' accounts');
    }

    get hasSearch() {
        return !!(this.searchTerm || '').trim();
    }

    get batchStatusClass() {
        return batchBadge(this.batch ? this.batch.Status__c : '');
    }

    get batchMetrics() {
        const b = this.batch;
        return [
            { id: 'total', tone: 'jobs', label: 'Jobs', value: b.Total_Jobs__c || 0 },
            { id: 'succeeded', tone: 'success', label: 'Migrated', value: b.Succeeded_Jobs__c || 0 },
            { id: 'failed', tone: 'failed', label: 'Failed', value: b.Failed_Jobs__c || 0 }
        ];
    }

    get batchSteps() {
        return batchPipeline(this.jobs);
    }

    get failureGroups() {
        return failureGroups(this.jobs);
    }

    get hasFailures() {
        return this.failureGroups.length > 0;
    }

    get showHeaderRetry() {
        return this.canRetry && !this.hasFailures;
    }

    get failureTotal() {
        const n = this.failureGroups.reduce((s, g) => s + g.count, 0);
        const kinds = this.failureGroups.length;
        return n + (n === 1 ? ' contract failed' : ' contracts failed') + ' · ' + kinds + (kinds === 1 ? ' reason' : ' reasons');
    }

    get jobsExpanded() {
        return this.showJobs ? 'true' : 'false';
    }

    get jobsToggleLabel() {
        return (this.showJobs ? 'Hide' : 'Show') + ' job details (' + this.jobs.length + ')';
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
        const key = event.target.dataset.key;
        this.selectedByAccount = { ...this.selectedByAccount, [key]: event.detail.selectedRows.map((r) => r.id) };
        this.selectedIds = Object.values(this.selectedByAccount).flat();
        this.selectedRowKeys = this.selectedIds;
    }

    handleRowAction(event) {
        const row = event.detail.row;
        if (event.detail.action.name === 'view_family') {
            ContractFamilyModal.open({ size: 'medium', label: 'Contract family', description: 'Contract family',
                contractId: row.id, contractNumber: row.contractNumber });
        }
    }

    handleAccountChange(event) {
        this.accountId = event.detail.recordId || null;
        this.clearSelection();
    }

    handleToggleSection(event) {
        const key = event.currentTarget.dataset.key;
        const open = this.groups.find((g) => g.key === key).open;
        this.openKeys = { ...this.openKeys, [key]: !open };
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

    handleSearch(event) {
        this.searchTerm = event.target.value;
    }

    handleClearSearch() {
        this.searchTerm = '';
    }

    handleToggleJobs() {
        this.showJobs = !this.showJobs;
    }

    handleClearSelection() {
        this.clearSelection();
    }

    clearSelection() {
        this.selectedIds = [];
        this.selectedRowKeys = [];
        this.selectedByAccount = {};
    }

    handleStatusTab(event) {
        const tab = event.currentTarget.dataset.tab;
        if (tab !== this.statusTab) {
            this.statusTab = tab;
            this.clearSelection();
        }
    }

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

    handleTestCasesOnly(event) {
        this.testCasesOnly = event.target.checked;
        this.clearSelection();
    }

    handleFilter(event) {
        this.migrationFilter = event.detail.value;
        this.clearSelection();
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
            this.clearSelection();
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
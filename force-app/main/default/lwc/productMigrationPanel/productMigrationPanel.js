import { LightningElement } from 'lwc';
import LightningConfirm from 'lightning/confirm';
import getOptions from '@salesforce/apex/ProductMigrationController.getOptions';
import getProducts from '@salesforce/apex/ProductMigrationController.getProductsByStructure';
import createCatalog from '@salesforce/apex/ProductMigrationController.createCatalog';
import getRecentBatches from '@salesforce/apex/ProductMigrationController.getRecentBatches';
import getBatch from '@salesforce/apex/ProductMigrationController.getBatch';
import getArtifactPage from '@salesforce/apex/ProductMigrationController.getArtifactPage';
import startPreview from '@salesforce/apex/ProductMigrationController.startPreview';
import startExecution from '@salesforce/apex/ProductMigrationController.startExecution';
import retryExecution from '@salesforce/apex/ProductMigrationController.retryExecution';
import rollbackExecution from '@salesforce/apex/ProductMigrationController.rollbackExecution';

const option = (label, value) => ({ label, value });
const column = (label, fieldName, extra = {}) => ({ label, fieldName, ...extra });
const terminal = new Set(['Completed', 'Completed With Errors', 'Dispatch Failed']);
const pageSize = 50;
const SEARCH_DELAY = 300;
const bookModes = [option('Reuse source price book', 'reuse'), option('Use an existing price book', 'existing'),
    option('Create a new price book', 'create')];
const sections = {
    'D1 Product Preview': [option('Record changes', 'records'), option('Warnings and blockers', 'issues'), option('Product outcomes', 'products')],
    'D1 Migration Report': [option('Product outcomes', 'products'), option('Record results', 'records'), option('Verification issues', 'issues')],
    'D1 Rollback Report': [option('Removed or restored', 'removedOrRestored'), option('Retained records', 'retained'), option('Rollback errors', 'errors')]
};
const reportColumns = {
    records: [column('Object', 'object'), column('Action', 'displayStatus'), column('Source ID', 'displaySource'),
        column('Target ID', 'displayTarget'), column('Reason', 'displayDetail', { wrapText: true })],
    issues: [column('Severity', 'severity'), column('Code', 'code'), column('Product or target ID', 'displaySource'),
        column('Message', 'displayDetail', { wrapText: true })],
    products: [column('Source product', 'displaySource'), column('Target product', 'displayTarget'),
        column('Outcome', 'outcome'), column('Runtime Ready', 'runtimeReadyLabel'),
        column('Pending dependencies or issues', 'displayDetail', { wrapText: true })],
    rollback: [column('Object', 'object'), column('Operation', 'key'), column('Target ID', 'displayTarget'),
        column('Result', 'displayDetail', { wrapText: true })]
};

function errorText(error) {
    return error?.body?.message || error?.message || 'The product migration request failed.';
}

function dependencies(value) {
    try {
        const data = JSON.parse(value || '[]');
        return Array.isArray(data) ? data.join(', ') : data.detail || '';
    } catch {
        return value;
    }
}

export default class ProductMigrationPanel extends LightningElement {
    strategyOptions = [option('Create new RCA Product2 records', 'create_new'), option('Enable existing Product2 records (Later phase)', 'in_place')];
    structureOptions = [option('Standalone → Standalone', 'standalone'), option('Bundle → Bundle', 'bundle')];
    selectionOptions = [option('Migrate selected products', 'selected'), option('Migrate all CPQ-managed products', 'all')];
    catalogModes = [option('Reuse an existing Sales catalog', 'reuse'), option('Create a Sales catalog', 'create')];
    entryOptions = [option('Price books with entries', 'entries'), option('Price books only', 'books')];
    productColumns = [column('CPQ Product', 'Name'), column('Product Code', 'ProductCode'), column('Structure', 'structureLabel'),
        column('Family', 'Family'), column('Subscription Type', 'SBQQ__SubscriptionType__c'), column('Test Case', 'Migration_Test_Case__c')];
    jobColumns = [column('CPQ Product', 'sourceName'), column('RCA Product', 'targetUrl', { type: 'url',
        typeAttributes: { label: { fieldName: 'targetName' }, target: '_blank' } }),
    column('Status', 'Status__c'), column('Outcome', 'Outcome__c'),
    column('Runtime Ready', 'runtimeReadyLabel'), column('Details', 'detail', { wrapText: true })];
    countColumns = [column('Object', 'object'), ...['create', 'reuse', 'update', 'skip'].map((name) =>
        column(name[0].toUpperCase() + name.slice(1), name, { type: 'number' }))];

    structures = ['standalone', 'bundle'];
    selection = 'selected';   // "Select all" picks every matching product; the old "all" mode is no longer offered
    matchIds = [];
    matchCapped = false;
    searchTimer;
    creatingCatalog = false;
    catalogError;
    testOnly = true;
    search = '';
    searchTerm = '';
    products = [];
    selectedIds = [];
    cursors = [null];
    nextCursor;
    loadingProducts = false;
    productRequest = 0;
    bookData = [];
    books = [];
    catalogs = [];
    catalogMode = 'reuse';
    catalogId;
    catalogName = '';
    entryMode = 'entries';
    prefix = '';
    mappings = [];
    mappingSerial = 0;
    history = [];
    batchId;
    view;
    jobs = [];
    error;
    busy = false;
    timer;
    pollCount = 0;
    fileId;
    section;
    reportPage = 0;
    reportTotal = 0;
    reportRows = [];
    reportMeta = {};
    actionCounts = [];
    downloadOnly = false;
    artifactRequest = 0;

    connectedCallback() { this.initialize(); }
    disconnectedCallback() {
        clearTimeout(this.timer);
        clearTimeout(this.searchTimer);
        this.productRequest++;
        this.artifactRequest++;
    }
    async initialize() {
        try {
            const [choices] = await Promise.all([getOptions(), this.updateHistory(), this.loadProducts(null)]);
            this.bookData = choices.books;
            this.books = choices.books.map((b) => option(b.Name, b.Id));
            this.catalogs = choices.catalogs.map((c) => option(c.Name, c.Id));
            this.catalogId = choices.catalogs.find((c) => c.Name === 'Migrated Products')?.Id || this.catalogs[0]?.value;
            if (!this.catalogId) { this.catalogMode = 'create'; }
            this.mappings = [{ key: ++this.mappingSerial, source_id: choices.books.find((b) => b.IsStandard)?.Id ||
                this.books[0]?.value, mode: 'reuse' }];
        } catch (error) {
            this.error = errorText(error);
        }
    }
    get selectProducts() { return this.selection === 'selected'; }
    get selectAll() { return this.selection === 'all'; }
    get nothingSelected() { return this.selectedIds.length === 0; }
    get createCatalog() { return this.catalogMode === 'create'; }
    get selectionLabel() { return this.selectedIds.length + ' selected'; }
    get hasSelection() { return this.selectedIds.length > 0; }
    get hasSearch() { return !!this.search; }
    get noStructures() { return this.structures.length === 0; }
    get standaloneOn() { return this.structures.includes('standalone'); }
    get bundleOn() { return this.structures.includes('bundle'); }
    get structureTiles() {
        return this.structureOptions.map((o) => {
            const on = this.structures.includes(o.value);
            return { ...o, isBundle: o.value === 'bundle', pressed: on ? 'true' : 'false', css: 'pm-tile' + (on ? ' pm-tile--on' : '') + ' pm-tile--' + o.value };
        });
    }
    get catalogTabs() {
        return this.catalogModes.map((o) => {
            const on = this.catalogMode === o.value;
            return { ...o, selected: on ? 'true' : 'false', css: 'mc-switch__btn' + (on ? ' mc-switch__btn--on' : '') };
        });
    }
    get entryTabs() {
        return this.entryOptions.map((o) => {
            const on = this.entryMode === o.value;
            return { ...o, selected: on ? 'true' : 'false', css: 'mc-switch__btn' + (on ? ' mc-switch__btn--on' : '') };
        });
    }
    get showCatalogActions() { return !!this.catalogName.trim(); }
    get createCatalogDisabled() { return this.creatingCatalog || !this.catalogName.trim(); }
    get matchCount() { return this.matchIds.length; }
    get allMatchesSelected() {
        return this.matchIds.length > 0 && this.matchIds.every((id) => this.selectedIds.includes(id));
    }
    get someMatchesSelected() {
        return !this.allMatchesSelected && this.matchIds.some((id) => this.selectedIds.includes(id));
    }
    get selectAllBoxCss() { return 'pm-check__box' + (this.someMatchesSelected ? ' pm-check__box--partial' : ''); }
    get selectAllDisabled() { return this.matchIds.length === 0 || this.loadingProducts; }
    get selectAllLabel() { return 'Select all' + (this.matchIds.length ? ' ' + this.matchIds.length + (this.matchCapped ? '+' : '') : ''); }
    get productCountText() {
        if (this.loadingProducts) { return 'Loading products…'; }
        const n = this.matchIds.length;
        if (!n) { return 'No CPQ products match the filters'; }
        return (this.matchCapped ? 'More than ' + n : n) + ' CPQ product' + (n === 1 ? '' : 's') + ' match the filters';
    }
    get hasMultiplePages() { return !this.previousDisabled || !this.nextDisabled; }
    get catalogSummary() {
        if (this.createCatalog) { return 'No catalog yet'; }
        return this.catalogs.find((c) => c.value === this.catalogId)?.label || 'No catalog';
    }
    get structureSummary() {
        return this.structureOptions.filter((o) => this.structures.includes(o.value)).map((o) => o.label.split(' ')[0]).join(' + ') || 'No structure';
    }
    get bookSummary() {
        const n = this.mappings.length;
        return n + ' price book' + (n === 1 ? '' : 's') + (this.entryMode === 'entries' ? ' with entries' : ' only');
    }
    get hasError() { return !!this.error; }
    get pageSelectedIds() { return this.products.filter((p) => this.selectedIds.includes(p.Id)).map((p) => p.Id); }
    get previousDisabled() { return this.cursors.length < 2 || this.loadingProducts; }
    get nextDisabled() { return !this.nextCursor || this.loadingProducts; }
    get noBatch() { return !this.batchId; }
    get hasJobs() { return this.jobs.length > 0; }
    get hasFiles() { return !!this.view?.files?.length; }
    get hasActionCounts() { return this.actionCounts.length > 0; }
    get batchTitle() { return this.view.batch.Name + ' · ' + this.view.batch.Type__c; }
    get batchStatus() { return this.view.batch.Status__c; }
    get dispatchDetail() {
        const message = this.view.batch.Dispatch_Response__c;
        return message?.startsWith('PRODUCT_QUEUED:') ? 'Waiting for the migration service' : message;
    }
    get jobSummary() {
        const b = this.view.batch;
        return (b.Succeeded_Jobs__c || 0) + ' succeeded · ' + (b.Failed_Jobs__c || 0) + ' failed · ' + (b.Total_Jobs__c || 0) + ' total';
    }
    get previewDisabled() {
        const books = this.mappings.map((row) => row.source_id);
        return this.busy || !this.structures.length || (this.selectProducts && this.nothingSelected) ||
            this.createCatalog || !this.catalogId || !books.length ||
            new Set(books).size !== books.length || this.mappings.some((row) => !row.source_id ||
                (row.mode === 'existing' && !row.target_id) || (row.mode === 'create' && !row.name?.trim()));
    }
    get mappingRows() {
        return this.mappings.map((row) => {
            const standard = this.bookData.some((b) => b.Id === row.source_id && b.IsStandard);
            return { ...row, isStandard: standard, modes: standard ? bookModes.slice(0, 1) : bookModes,
                isExisting: row.mode === 'existing', isCreate: row.mode === 'create', only: this.mappings.length === 1 };
        });
    }
    handleStructures(event) { this.structures = event.detail.value; this.searchProducts(); }
    handleStructureTile(event) {
        const value = event.currentTarget.dataset.value;
        const next = this.structures.includes(value) ? this.structures.filter((v) => v !== value) : [...this.structures, value];
        this.structures = this.structureOptions.map((o) => o.value).filter((v) => next.includes(v));
        this.searchProducts();
    }
    handleSelectionMode(event) { this.selection = event.detail.value; }
    handleCatalogMode(event) { this.catalogMode = event.detail?.value ?? event.currentTarget.dataset.value; this.catalogError = undefined; }
    handleCatalog(event) { this.catalogId = event.detail.value; }
    handleCatalogName(event) { this.catalogName = event.target.value; this.catalogError = undefined; }
    handleCatalogCancel() { this.catalogName = ''; this.catalogError = undefined; }
    handleCatalogKey(event) { if (event.key === 'Enter' && !this.createCatalogDisabled) { this.handleCatalogCreate(); } }
    async handleCatalogCreate() {
        const name = this.catalogName.trim();
        if (!name) { return; }
        this.creatingCatalog = true;
        this.catalogError = undefined;
        try {
            const created = await createCatalog({ name });
            this.catalogs = [...this.catalogs.filter((c) => c.value !== created.Id), option(created.Name, created.Id)]
                .sort((a, b) => a.label.localeCompare(b.label));
            this.catalogId = created.Id;
            this.catalogMode = 'reuse';
            this.catalogName = '';
        } catch (error) {
            this.catalogError = errorText(error);
        } finally {
            this.creatingCatalog = false;
        }
    }
    handlePrefix(event) { this.prefix = event.target.value; }
    handleEntryMode(event) { this.entryMode = event.detail?.value ?? event.currentTarget.dataset.value; }
    // live search: the list follows the text as it is typed (short pause so each key is not a server call)
    handleSearchText(event) {
        this.search = event.target.value;
        clearTimeout(this.searchTimer);
        // eslint-disable-next-line @lwc/lwc/no-async-operation
        this.searchTimer = setTimeout(() => this.searchProducts(), SEARCH_DELAY);
    }
    handleSearchKey(event) { if (event.key === 'Enter') { clearTimeout(this.searchTimer); this.searchProducts(); } }
    handleClearSearch() { this.search = ''; clearTimeout(this.searchTimer); this.searchProducts(); }
    handleSelectAll(event) {
        const matches = new Set(this.matchIds);
        const others = this.selectedIds.filter((id) => !matches.has(id));
        this.selectedIds = event.target.checked ? [...others, ...this.matchIds] : others;
    }
    handleTestFilter(event) { this.testOnly = event.target.checked; this.searchProducts(); }
    clearSelection() { this.selectedIds = []; }
    handleRows(event) {
        const page = new Set(this.products.map((row) => row.Id));
        this.selectedIds = [...this.selectedIds.filter((id) => !page.has(id)), ...event.detail.selectedRows.map((row) => row.Id)];
    }
    searchProducts() {
        clearTimeout(this.searchTimer);
        this.searchTerm = this.search.trim();
        this.cursors = [null];
        this.loadProducts(null);
    }
    previousProducts() {
        this.cursors = this.cursors.slice(0, -1);
        this.loadProducts(this.cursors[this.cursors.length - 1]);
    }
    nextProducts() {
        this.cursors = [...this.cursors, this.nextCursor];
        this.loadProducts(this.nextCursor);
    }
    async loadProducts(cursor) {
        const request = ++this.productRequest;
        this.loadingProducts = true;
        try {
            const result = await getProducts({ search: this.searchTerm, testOnly: this.testOnly, cursor,
                structures: this.structures });
            if (request === this.productRequest) {
                const bundles = new Set(result.bundleIds || []);
                this.products = result.products.map((p) => ({ ...p, structureLabel: bundles.has(p.Id) ? 'Bundle' : 'Standalone' }));
                this.nextCursor = result.nextCursor;
                if (cursor === null) {
                    this.matchIds = result.matchIds || [];
                    this.matchCapped = result.matchCapped === true;
                }
            }
        } catch (error) {
            if (request === this.productRequest) { this.error = errorText(error); }
        } finally {
            if (request === this.productRequest) { this.loadingProducts = false; }
        }
    }
    addMapping() { this.mappings = [...this.mappings, { key: ++this.mappingSerial, mode: 'reuse' }]; }
    removeMapping(event) { this.mappings = this.mappings.filter((row) => row.key !== Number(event.currentTarget.dataset.key)); }
    updateMapping(event) {
        const { key, field } = event.currentTarget.dataset;
        const value = event.detail.value ?? event.target.value;
        this.mappings = this.mappings.map((row) => {
            if (row.key !== Number(key)) { return row; }
            const changed = { ...row, [field]: value };
            if (field === 'source_id' && this.bookData.some((b) => b.Id === value && b.IsStandard)) {
                changed.mode = 'reuse';
            }
            return changed;
        });
    }
    get configuration() {
        return JSON.stringify({
            strategy: 'create_new', selection: this.selection, product_ids: this.selectProducts ? this.selectedIds : [],
            structures: this.structures, product_code_prefix: this.prefix,
            catalog: this.createCatalog ? { mode: 'create', name: this.catalogName.trim() } : { mode: 'reuse', target_id: this.catalogId },
            price_books: this.mappings.map((m) => ({ source_id: m.source_id, mode: m.mode,
                ...(m.mode === 'existing' && { target_id: m.target_id }), ...(m.mode === 'create' && { name: m.name.trim() }) })),
            include_price_entries: this.entryMode === 'entries'
        });
    }
    async updateHistory() {
        try {
            this.history = (await getRecentBatches()).map((r) => option([r.Name, r.Type__c, r.Status__c].join(' · '), r.Id));
        } catch (error) {
            this.error = errorText(error);
        }
    }
    handleHistory(event) { this.openBatch(event.detail.value); }
    handlePreview() { return this.send(() => startPreview({ configuration: this.configuration })); }
    async handleExecute() {
        const previewId = this.batchId;
        const confirmed = await LightningConfirm.open({ label: 'Migrate reviewed preview', theme: 'warning',
            message: 'Apply the saved configuration and catalog changes in this preview?' });
        if (confirmed && previewId === this.batchId) { await this.send(() => startExecution({ previewId })); }
    }
    handleRetry() {
        const batchId = this.batchId;
        return this.send(async () => { await retryExecution({ batchId }); return batchId; });
    }
    async handleRollback() {
        const batchId = this.batchId;
        const confirmed = await LightningConfirm.open({ label: 'Roll back product migration', theme: 'error',
            message: 'Remove the catalog records created by this batch and restore its modified fields? Referenced records will be retained.' });
        if (confirmed && batchId === this.batchId) {
            await this.send(async () => { await rollbackExecution({ batchId, confirm: true }); return batchId; });
        }
    }
    async send(action) {
        this.busy = true;
        this.error = undefined;
        try {
            await this.openBatch(await action());
            await this.updateHistory();
        } catch (error) {
            this.error = errorText(error);
        } finally {
            this.busy = false;
        }
    }
    async openBatch(batchId) {
        clearTimeout(this.timer);
        this.batchId = batchId;
        this.view = undefined;
        this.fileId = undefined;
        this.artifactRequest++;
        this.pollCount = 0;
        await this.refreshBatch();
    }
    async refreshBatch() {
        clearTimeout(this.timer);
        const batchId = this.batchId;
        if (!batchId) { return; }
        try {
            const view = await getBatch({ batchId });
            if (batchId !== this.batchId || !this.isConnected) { return; }
            this.view = view;
            this.jobs = view.jobs.map((j) => ({ ...j, sourceName: j.CPQ_Product__r?.Name, targetName: j.RCA_Product__r?.Name,
                targetUrl: j.RCA_Product__c ? '/lightning/r/Product2/' + j.RCA_Product__c + '/view' : undefined,
                runtimeReadyLabel: j.Runtime_Ready__c ? 'Yes' : 'No',
                detail: [j.Error_Code__c, j.Error_Message__c, dependencies(j.Pending_Dependencies__c)].filter(Boolean).join(' · ') }));
            if (view.files.length && !view.files.some((f) => f.Id === this.fileId)) {
                await this.openFile(view.files[0].Id);
            }
            const detail = view.batch.Dispatch_Response__c || '';
            const stopped = /^(RECOVERY_REQUIRED|PRODUCT_DISPATCH_UNCONFIRMED|PRODUCT_BATCH_BUSY)/.test(detail);
            if ((detail.startsWith('PRODUCT_QUEUED:') || !terminal.has(view.batch.Status__c)) && !stopped) {
                if (++this.pollCount < 450) { this.timer = setTimeout(() => this.refreshBatch(), 4000); }
            } else {
                await this.updateHistory();
            }
        } catch (error) {
            if (batchId === this.batchId) { this.error = errorText(error); }
        }
    }
    get currentFile() { return this.view?.files.find((f) => f.Id === this.fileId); }
    get fileOptions() { return (this.view?.files || []).map((f) => option(f.Title, f.Id)); }
    get sectionOptions() { return sections[this.currentFile?.Title] || []; }
    get downloadUrl() { return '/sfc/servlet.shepherd/version/download/' + this.fileId; }
    get reportColumns() { return reportColumns[this.section] || reportColumns.rollback; }
    get reportPreviousDisabled() { return this.reportPage === 0; }
    get reportNextDisabled() { return (this.reportPage + 1) * pageSize >= this.reportTotal; }
    get reportRange() {
        return this.reportTotal ? (this.reportPage * pageSize + 1) + '–' +
            Math.min(this.reportTotal, (this.reportPage + 1) * pageSize) + ' of ' + this.reportTotal : 'No rows';
    }
    get summaryText() {
        const s = this.reportMeta.summary;
        if (!s) { return this.reportMeta.complete == null ? '' : this.reportMeta.complete ? 'Rollback complete' : 'Rollback needs review'; }
        if (s.outcomes) {
            return [...Object.entries(s.outcomes).map(([key, count]) => count + ' ' + key.toLowerCase()), s.runtimeReady + ' runtime-ready'].join(' · ');
        }
        return [s.selectedProducts + ' selected', s.standaloneProducts + ' standalone', s.bundleProducts + ' bundles',
            s.dependentProducts + ' dependent products', s.productFeatures + ' features', s.productOptions + ' options',
            s.sellingModels + ' selling models', s.priceBooks + ' price books', s.priceBookEntries + ' entries',
            s.warnings + ' warnings', s.blockers + ' blockers', s.pendingProducts + ' products with pending dependencies'].join(' · ');
    }
    get refreshText() {
        return this.reportMeta.refresh?.message || this.reportMeta.refresh?.status ||
            (this.reportMeta.refreshPending ? 'Catalog refresh pending' : '');
    }
    handleFile(event) { return this.openFile(event.detail.value); }
    async openFile(fileId) {
        this.fileId = fileId;
        this.section = this.sectionOptions[0]?.value;
        this.reportPage = 0;
        if (this.section) { await this.loadArtifact(); }
    }
    handleSection(event) { this.section = event.detail.value; this.reportPage = 0; return this.loadArtifact(); }
    previousReport() { this.reportPage--; return this.loadArtifact(); }
    nextReport() { this.reportPage++; return this.loadArtifact(); }
    async loadArtifact() {
        const request = ++this.artifactRequest;
        try {
            const page = await getArtifactPage({ batchId: this.batchId, versionId: this.fileId, section: this.section, page: this.reportPage });
            if (request !== this.artifactRequest) { return; }
            this.downloadOnly = page.downloadOnly;
            this.reportMeta = JSON.parse(page.summary || '{}');
            this.actionCounts = Object.entries(this.reportMeta.summary?.actions || {}).map(([object, counts]) => ({ object, ...counts }));
            this.reportTotal = page.total;
            this.reportRows = JSON.parse(page.rows || '[]').map((row, index) => ({ ...row, uiKey: this.reportPage + ':' + index,
                displayStatus: row.action || row.result || row.plannedAction,
                displaySource: row.sourceId || row.source_id || row.product_id || row.targetId,
                displayTarget: row.targetId || row.target_id,
                runtimeReadyLabel: row.runtimeReady == null ? '' : row.runtimeReady ? 'Yes' : 'No',
                displayDetail: [row.reason, row.message, row.error?.message, ...(row.pendingDependencies || []),
                    ...(row.issues || []).map((issue) => issue.message), row.runtimeCheck?.message].filter(Boolean).join(' · ') }));
        } catch (error) {
            if (request === this.artifactRequest) { this.error = errorText(error); }
        }
    }
}
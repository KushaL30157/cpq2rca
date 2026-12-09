// Phase 36: the Review Mapping screen. One tab per migration (service endpoint), Quote Migration first; inside it one
// tab per RCA object, each a table of CPQ source field -> RCA target field.
// D-151: built-in rows are read-only. D-152/D-153/D-155: on the five 1:1 object pairs any console user can add a
// custom mapping (c-mapping-editor), and deactivate or delete a custom row; the service validates and stores it.
import LightningModal from 'lightning/modal';
import LightningConfirm from 'lightning/confirm';
import Toast from 'lightning/toast';
import getMappings from '@salesforce/apex/MappingReviewController.getMappings';
import deactivateMapping from '@salesforce/apex/MappingReviewController.deactivateMapping';
import deleteMapping from '@salesforce/apex/MappingReviewController.deleteMapping';
import reloadMappings from '@salesforce/apex/MappingReviewController.reloadMappings';

const ROW_ACTIONS = (row, done) => {
    if (row.origin !== 'custom') {
        done([{ label: 'Built-in: read-only', name: 'none', disabled: true }]);
        return;
    }
    const actions = [];
    if (row.active) actions.push({ label: 'Deactivate', name: 'deactivate' });
    actions.push({ label: 'Delete', name: 'delete' });
    done(actions);
};

const COLUMNS = [
    { label: 'CPQ Source Field', fieldName: 'sourceLabel', wrapText: true },
    { label: 'RCA Target Field', fieldName: 'targetField', wrapText: true },
    { label: 'Mapping Description', fieldName: 'descriptionLabel', wrapText: true },
    { label: 'Kind', fieldName: 'kind', initialWidth: 100 },
    { label: 'Path', fieldName: 'pathLabel', wrapText: true, initialWidth: 180 },
    { label: 'Origin', fieldName: 'originLabel', initialWidth: 130 },
    { label: 'Requested By', fieldName: 'requestedBy', initialWidth: 140 },
    { label: 'Requested At', fieldName: 'requestedAt', type: 'date', initialWidth: 150,
        typeAttributes: { year: 'numeric', month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' } },
    { type: 'action', typeAttributes: { rowActions: ROW_ACTIONS } }
];

const message = (e) => (e && e.body && e.body.message) || (e && e.message) || 'Unexpected error';

const originLabel = (r) => {
    if (r.origin !== 'custom') return 'Built-in';
    return r.active ? `Custom ${r.name || ''}`.trim() : `Custom ${r.name || ''} (deactivated)`;
};

const descriptionLabel = (r) => {
    if (r.origin === 'custom' && r.kind === 'Constant') {
        return `Constant "${r.constantValue}".` + (r.description ? ` ${r.description}` : '');
    }
    return r.description || '';
};

export default class MappingReviewModal extends LightningModal {
    columns = COLUMNS;
    partitions = [];
    loading = true;
    busy = false;
    errorMessage;
    customEnabled = false;
    customError;
    includeInactive = false;
    editor;
    activePartition;
    activeObject;

    connectedCallback() {
        this.load();
    }

    get customDisabled() {
        return !this.customEnabled;
    }

    async load() {
        this.loading = true;
        this.errorMessage = undefined;
        try {
            const body = JSON.parse(await getMappings({ includeInactive: this.includeInactive }));
            this.customEnabled = body.customEnabled === true;
            this.customError = body.customError;
            this.partitions = (body.partitions || []).map((p) => ({
                ...p,
                endpointLabel: 'Endpoint ' + p.endpoint,
                objects: (p.objects || []).map((o) => {
                    const rows = (o.rows || []).map((r) => ({
                        ...r,
                        sourceLabel: r.sourceField || '—',
                        pathLabel: (r.paths || []).join(', ') || 'All',
                        originLabel: originLabel(r),
                        descriptionLabel: descriptionLabel(r)
                    }));
                    const custom = rows.filter((r) => r.origin === 'custom').length;
                    return {
                        ...o,
                        rows,
                        sourceLabel: o.sourceObject || '— (no single CPQ object)',
                        tabLabel: `${o.label} (${rows.length - custom}${custom ? ' + ' + custom : ''})`
                    };
                })
            }));
        } catch (e) {
            this.errorMessage = message(e);
        } finally {
            this.loading = false;
        }
    }

    findObject(partitionKey, objectKey) {
        const p = this.partitions.find((x) => x.key === partitionKey);
        return p && p.objects.find((o) => o.key === objectKey);
    }

    handlePartitionActive(e) {
        this.activePartition = e.target.value;
    }
    handleObjectActive(e) {
        this.activeObject = e.target.value;
    }

    handleRetry() {
        this.load();
    }

    handleInactive(e) {
        this.includeInactive = e.target.checked;
        this.load();
    }

    async handleReload() {
        this.busy = true;
        try {
            const result = JSON.parse(await reloadMappings());
            Toast.show({ label: `Reloaded ${result.count} custom mapping(s) from Salesforce`, variant: 'success' }, this);
            await this.load();
        } catch (e) {
            Toast.show({ label: 'Reload failed', message: message(e), variant: 'error', mode: 'sticky' }, this);
        } finally {
            this.busy = false;
        }
    }

    handleAdd(e) {
        const o = this.findObject(e.target.dataset.partition, e.target.dataset.key);
        this.activePartition = e.target.dataset.partition;
        this.activeObject = e.target.dataset.key;
        this.editor = { pair: o.pair, sourceObject: o.sourceObject, targetObject: o.targetObject };
    }

    handleEditorCancel() {
        this.editor = undefined;
    }

    async handleSaved(e) {
        this.editor = undefined;
        Toast.show({ label: `Mapping ${e.detail.name} added: ${e.detail.targetField}`, variant: 'success' }, this);
        await this.load();
    }

    async handleRowAction(e) {
        const action = e.detail.action.name;
        const row = e.detail.row;
        if (row.origin !== 'custom' || (action !== 'deactivate' && action !== 'delete')) return;
        const verb = action === 'delete' ? 'Delete' : 'Deactivate';
        const ok = await LightningConfirm.open({
            label: `${verb} ${row.name}?`,
            message: action === 'delete'
                ? `The custom mapping to ${row.targetField} is removed for good. Migrations already run keep their values.`
                : `Migrations stop writing ${row.targetField}. The record stays, deactivated, for the audit trail.`,
            variant: 'header',
            theme: action === 'delete' ? 'error' : 'warning'
        });
        if (!ok) return;
        try {
            if (action === 'delete') {
                await deleteMapping({ mappingId: row.id });
            } else {
                await deactivateMapping({ mappingId: row.id });
            }
            Toast.show({ label: `${row.name} ${action === 'delete' ? 'deleted' : 'deactivated'}`, variant: 'success' }, this);
            await this.load();
        } catch (err) {
            Toast.show({ label: `${verb} failed`, message: message(err), variant: 'error', mode: 'sticky' }, this);
        }
    }

    handleClose() {
        this.close();
    }
}

// Phase 36: the Review Mapping screen. One tab per migration (service endpoint), Quote Migration first; inside it one
// tab per RCA object, each a table of CPQ source field -> RCA target field.
// D-151: built-in rows are read-only. D-152/D-153/D-155: on the five 1:1 object pairs any console user can add a
// custom mapping (c-mapping-editor), and deactivate or delete a custom row; the service validates and stores it.
// UI: the tabs and the table are drawn by this component (migration switch, object rail, wired mapping rows); the
// data, the actions and the Apex calls are the same as before.
import LightningModal from 'lightning/modal';
import LightningConfirm from 'lightning/confirm';
import Toast from 'lightning/toast';
import getMappings from '@salesforce/apex/MappingReviewController.getMappings';
import deactivateMapping from '@salesforce/apex/MappingReviewController.deactivateMapping';
import deleteMapping from '@salesforce/apex/MappingReviewController.deleteMapping';
import reloadMappings from '@salesforce/apex/MappingReviewController.reloadMappings';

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

// presentation only: classes and flags for the wired row
const decorateRow = (r, n) => {
    const custom = r.origin === 'custom';
    const inactive = custom && !r.active;
    const constantText = r.kind === 'Constant' && r.constantValue !== undefined && r.constantValue !== null ? `"${r.constantValue}"` : '';
    const constant = constantText !== '';
    let css = 'mr-row';
    if (custom) css += ' mr-row--custom';
    if (inactive) css += ' mr-row--off';
    if (constant) css += ' mr-row--const';
    return {
        isCustom: custom,
        isConstant: constant,
        constantText,
        canDeactivate: custom && r.active,
        canDelete: custom,
        rowCss: css,
        rowStyle: `--i:${Math.min(n, 14)}`,
        originText: custom ? (inactive ? 'Deactivated' : 'Custom') : 'Built-in',
        originName: custom ? r.name || '' : '',
        kindText: r.kind || ''
    };
};

export default class MappingReviewModal extends LightningModal {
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
                    const rows = (o.rows || []).map((r, n) => ({
                        ...r,
                        sourceLabel: r.sourceField || '—',
                        pathLabel: (r.paths || []).join(', ') || 'All',
                        originLabel: originLabel(r),
                        descriptionLabel: descriptionLabel(r),
                        ...decorateRow(r, n)
                    }));
                    const custom = rows.filter((r) => r.origin === 'custom').length;
                    return {
                        ...o,
                        rows,
                        sourceLabel: o.sourceObject || '— (no single CPQ object)',
                        tabLabel: `${o.label} (${rows.length - custom}${custom ? ' + ' + custom : ''})`,
                        builtInCount: rows.length - custom,
                        customCount: custom,
                        hasCustom: custom > 0,
                        hasRows: rows.length > 0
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

    // ---- view state (same rule as the old tabsets: unknown or empty value shows the first tab)
    get currentPartition() {
        return this.partitions.find((p) => p.key === this.activePartition) || this.partitions[0];
    }

    get currentObject() {
        const p = this.currentPartition;
        if (!p) return undefined;
        return p.objects.find((o) => o.key === this.activeObject) || p.objects[0];
    }

    get partitionTabs() {
        const current = this.currentPartition;
        return this.partitions.map((p) => {
            const on = current && p.key === current.key;
            return {
                key: p.key,
                label: p.label,
                selected: on ? 'true' : 'false',
                css: 'mc-switch__btn' + (on ? ' mc-switch__btn--on' : '')
            };
        });
    }

    get objectTabs() {
        const p = this.currentPartition;
        const current = this.currentObject;
        if (!p) return [];
        return p.objects.map((o, n) => {
            const on = current && o.key === current.key;
            return {
                ...o,
                selected: on ? 'true' : 'false',
                css: 'mr-obj' + (on ? ' mr-obj--on' : ''),
                style: `--i:${Math.min(n, 10)}`
            };
        });
    }

    // single-item list so the bridge and the rows re-render (and re-animate) when the object changes
    get currentObjectList() {
        const o = this.currentObject;
        return o ? [o] : [];
    }

    get hasPartitions() {
        return this.partitions.length > 0;
    }

    // ---- tab switching (replaces lightning-tab onactive)
    handlePartitionActive(e) {
        this.activePartition = e.currentTarget.dataset.key;
    }
    handleObjectActive(e) {
        this.activeObject = e.currentTarget.dataset.key;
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
        const ds = e.currentTarget.dataset;
        const o = this.findObject(ds.partition, ds.key);
        this.activePartition = ds.partition;
        this.activeObject = ds.key;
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

    // row buttons (replace the datatable row-action menu): same actions, same handler
    handleRowButton(e) {
        const ds = e.currentTarget.dataset;
        const o = this.currentObject;
        const row = o && o.rows.find((r) => r.key === ds.row);
        if (!row) return;
        this.handleRowAction({ detail: { action: { name: ds.action }, row } });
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
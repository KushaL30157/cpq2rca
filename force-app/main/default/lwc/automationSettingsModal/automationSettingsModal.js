// Phase 44 (D-207..D-211, D-214, D-218): which objects' automation is switched off during migrations, what that means
// today (the service's preview), and how to exclude one automation. Saving is two Apex calls (D-218): saveScope records
// the changed rows, deployChange sends them as a metadata deploy; the callback sets the change's status, polled here.
import LightningModal from 'lightning/modal';
import getScope from '@salesforce/apex/AutomationSettingsController.getScope';
import saveScope from '@salesforce/apex/AutomationSettingsController.saveScope';
import deployChange from '@salesforce/apex/AutomationSettingsController.deployChange';
import getChange from '@salesforce/apex/AutomationSettingsController.getChange';
import getPreview from '@salesforce/apex/AutomationSettingsController.getPreview';
import { groupComponents, SETUP_URL } from 'c/automationViewUtils';

const message = (e) => (e && e.body && e.body.message) || (e && e.message) || 'Unexpected error';
const POLL_MS = 2000;
const POLL_MAX = 45;

export default class AutomationSettingsModal extends LightningModal {
    loading = true;
    errorMessage;
    rows = [];
    canSave = false;
    blockedBy;
    lastChange;
    saving = false;
    saveMessage;
    saveVariant;
    newObject = '';
    newReason = '';
    previewLoading = true;
    previewError;
    preview;
    copied;
    setupUrl = SETUP_URL;

    connectedCallback() {
        this.loadScope();
        this.loadPreview();
    }

    async loadScope() {
        this.loading = true;
        this.errorMessage = null;
        try {
            const s = await getScope();
            this.rows = (s.rows || []).map((r, i) => ({ ...r, key: 'r' + i, saved: r.active }));
            this.canSave = s.canSave;
            this.blockedBy = s.blockedBy;
            this.lastChange = s.lastChange;
        } catch (e) {
            this.errorMessage = message(e);
        }
        this.loading = false;
    }

    async loadPreview() {
        this.previewLoading = true;
        this.previewError = null;
        try {
            this.preview = JSON.parse(await getPreview());
        } catch (e) {
            this.previewError = message(e);
            this.preview = null;
        }
        this.previewLoading = false;
    }

    get editable() { return this.canSave && !this.blockedBy && !this.saving; }
    get readOnly() { return !this.editable; }
    get notAdmin() { return !this.canSave; }
    get saveDisabled() { return !this.editable; }
    get activeCount() { return this.rows.filter((r) => r.active).length; }
    get uncheckedDefaults() {
        return this.rows.filter((r) => r.isDefault && !r.active).map((r) => r.objectName).join(', ');
    }
    get lastChangeText() {
        const c = this.lastChange;
        if (!c) return null;
        return c.name + ': ' + c.status + (c.requestedBy ? ' (by ' + c.requestedBy + ')' : '') + (c.error ? ' - ' + c.error : '');
    }
    get blockedText() {
        return this.blockedBy ? 'Automation window ' + this.blockedBy.name + ' is ' + this.blockedBy.status
            + ': the scope cannot be changed until it is restored.' : null;
    }

    get previewComponents() {
        if (!this.preview) return [];
        if (this.preview.openWindow && this.preview.openWindow.components) return this.preview.openWindow.components;
        return (this.preview.report && this.preview.report.components) || [];
    }
    get groups() { return groupComponents(this.previewComponents); }
    get previewNote() { return this.preview ? this.preview.note : null; }
    get switchText() {
        if (!this.preview) return null;
        return this.preview.enabled
            ? 'Automation control is ON: every quote and contract batch switches these off while it runs.'
            : 'Automation control is OFF in the service: batches leave all automation on. This list shows what would be switched off.';
    }
    get unmatched() {
        const u = this.preview && this.preview.report && this.preview.report.unmatched_exclusions;
        return u && u.length ? u.map((x) => (Array.isArray(x) ? x.join(' ') : x)).join(', ') : null;
    }

    handleActive(event) {
        const key = event.target.dataset.key;
        this.rows = this.rows.map((r) => (r.key === key ? { ...r, active: event.target.checked } : r));
    }
    handleReason(event) {
        const key = event.target.dataset.key;
        this.rows = this.rows.map((r) => (r.key === key ? { ...r, reason: event.target.value } : r));
    }
    handleNewObject(event) { this.newObject = event.target.value; }
    handleNewReason(event) { this.newReason = event.target.value; }
    handleAdd() {
        const name = (this.newObject || '').trim();
        if (!name) return;
        if (this.rows.some((r) => (r.objectName || '').toLowerCase() === name.toLowerCase())) {
            this.saveMessage = name + ' is already in the list.';
            this.saveVariant = 'slds-text-color_error';
            return;
        }
        this.rows = [...this.rows, { key: 'n' + Date.now(), developerName: null, objectName: name, objectLabel: '(new)',
            active: true, reason: this.newReason, isDefault: false, saved: null }];
        this.newObject = '';
        this.newReason = '';
        this.saveMessage = null;
    }

    async handleSave() {
        this.saving = true;
        this.saveMessage = 'Saving…';
        this.saveVariant = '';
        try {
            const rows = this.rows.map((r) => ({ developerName: r.developerName, objectName: r.objectName,
                active: r.active, reason: r.reason }));
            const changeId = await saveScope({ rowsJson: JSON.stringify(rows) });
            await deployChange({ changeId });
            this.saveMessage = 'Deploying the change…';
            let change;
            for (let i = 0; i < POLL_MAX; i++) {
                // eslint-disable-next-line @lwc/lwc/no-async-operation
                await new Promise((resolve) => setTimeout(resolve, POLL_MS));
                change = await getChange({ changeId });
                if (change && change.status !== 'Queued') break;
            }
            if (change && change.status === 'Succeeded') {
                this.saveMessage = change.name + ' saved. It applies to the next migration batch.';
                this.saveVariant = 'slds-text-color_success';
            } else if (change && change.status === 'Failed') {
                this.saveMessage = change.name + ' failed: ' + (change.error || 'no detail');
                this.saveVariant = 'slds-text-color_error';
            } else {
                this.saveMessage = 'The change is still deploying. Reopen this window in a minute to see its status.';
                this.saveVariant = '';
            }
            await this.loadScope();
            this.loadPreview();
        } catch (e) {
            this.saveMessage = message(e);
            this.saveVariant = 'slds-text-color_error';
        }
        this.saving = false;
    }

    handleRefreshPreview() { this.loadPreview(); }

    async handleCopy(event) {
        const text = event.currentTarget.dataset.name;
        try {
            await navigator.clipboard.writeText(text);
            this.copied = 'Copied: ' + text;
        } catch (e) {
            this.copied = 'Copy failed; the name is: ' + text;
        }
    }

    handleClose() { this.close(); }
}

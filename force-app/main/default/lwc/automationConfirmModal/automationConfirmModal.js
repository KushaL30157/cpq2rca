// Phase 44 (D-213, D-216): shown before a windowed batch starts. Close value 'confirm' starts the batch; anything
// else (Cancel, X, Esc) starts nothing.
import { api } from 'lwc';
import LightningModal from 'lightning/modal';
import { groupComponents, SETUP_URL } from 'c/automationViewUtils';

export default class AutomationConfirmModal extends LightningModal {
    @api preview;
    @api actionLabel = 'Migrate';

    setupUrl = SETUP_URL;

    get will() { return this.preview ? this.preview.batchWill : null; }
    get isOpen() { return this.will === 'open'; }
    get isJoin() { return this.will === 'join'; }
    get isBlocked() { return this.will === 'blocked'; }
    get windowName() { return this.preview && this.preview.openWindow ? this.preview.openWindow.name : ''; }
    get windowStatus() { return this.preview && this.preview.openWindow ? this.preview.openWindow.status : ''; }

    // While a window is open the report misses what it switched off (D-216): show the window's own components.
    get components() {
        if (!this.preview) return [];
        if (this.preview.openWindow && this.preview.openWindow.components) return this.preview.openWindow.components;
        return (this.preview.report && this.preview.report.components) || [];
    }
    get groups() { return groupComponents(this.components); }
    get offGroup() { return this.groups[0]; }
    get onGroups() { return this.groups.slice(1).filter((g) => g.hasRows); }
    get offCount() { return this.offGroup.count; }
    get scopeObjects() {
        const s = this.preview && this.preview.report && this.preview.report.scope_objects;
        return s ? [...s].sort().join(', ') : '';
    }
    get unmatched() {
        const u = this.preview && this.preview.report && this.preview.report.unmatched_exclusions;
        return u && u.length ? u.map((x) => (Array.isArray(x) ? x.join(' ') : x)).join(', ') : null;
    }
    get confirmLabel() { return this.isBlocked ? 'Cannot start' : 'Switch off and ' + this.actionLabel.toLowerCase(); }
    get confirmDisabled() { return this.isBlocked; }

    handleConfirm() { this.close('confirm'); }
    handleCancel() { this.close('cancel'); }
}

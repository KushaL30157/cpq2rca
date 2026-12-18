// Phase 41g: shows when org automation is switched off for migration (or waits for a person after a restore), above the
// Quotes and Contracts tabs. Polls every 20 s. "Restore now" (Migration Admin only) asks the service to restore; while
// batches still hold the window it asks for confirmation first, because they would finish with automation back on.
import { LightningElement } from 'lwc';
import LightningConfirm from 'lightning/confirm';
import { ShowToastEvent } from 'lightning/platformShowToastEvent';
import getWindow from '@salesforce/apex/AutomationWindowController.getWindow';
import restoreNow from '@salesforce/apex/AutomationWindowController.restoreNow';

const POLL_MS = 20000;

export default class AutomationWindowPanel extends LightningElement {
    window;
    showDetails = false;
    busy = false;
    timer;

    connectedCallback() {
        this.load();
        this.timer = setInterval(() => this.load(), POLL_MS); // eslint-disable-line @lwc/lwc/no-async-operation
    }

    disconnectedCallback() {
        clearInterval(this.timer);
    }

    async load() {
        try {
            this.window = await getWindow();
        } catch (e) {
            this.window = undefined; // the console's own errors cover access problems
        }
    }

    get attention() {
        return this.window && this.window.needsAttention;
    }

    get boxClass() {
        return 'mc-alert ' + (this.attention ? 'mc-alert--error' : 'mc-alert--warn');
    }

    get iconStyle() {
        return '--ico: var(' + (this.attention ? '--i-x-circle' : '--i-lock-key') + ')';
    }

    get restoreClass() {
        return 'mc-btn ' + (this.attention ? 'mc-btn--danger' : '');
    }

    get detailsLabel() {
        return this.showDetails ? 'Hide details' : 'Details';
    }

    get detailsExpanded() {
        return this.showDetails ? 'true' : 'false';
    }

    get iconName() {
        return this.attention ? 'utility:error' : 'utility:warning';
    }

    get restoreVariant() {
        return this.attention ? 'destructive' : 'neutral';
    }

    get headline() {
        const w = this.window;
        if (w.status === 'Restore Failed') {
            return `Org automation was not fully restored (${w.name}). Some automations may still be off.`;
        }
        if (w.status === 'Drifted') {
            return `Org automation restored except changed automations (${w.name}): they were left as they are.`;
        }
        if (w.leaseExpired) {
            return `Org automation is still switched off (${w.name}) and its lease expired: the service may have stopped.`;
        }
        if (w.status === 'Restoring') {
            return `Org automation is being restored (${w.name}).`;
        }
        return `Org automation is switched off for migration (${w.name}, ${w.status}).`;
    }

    get detailLine() {
        const w = this.window;
        const parts = [];
        if (w.switchedOff) { parts.push(`${w.switchedOff} automation(s) off`); }
        if (w.since) { parts.push(`since ${new Date(w.since).toLocaleString()}`); }
        if (w.holders && w.holders.length) { parts.push(`held by ${w.holders.join(', ')}`); }
        if (w.leaseExpiresAt) { parts.push(`lease until ${new Date(w.leaseExpiresAt).toLocaleString()}`); }
        return parts.join(' · ');
    }

    toggleDetails() {
        this.showDetails = !this.showDetails;
    }

    async handleRestore() {
        const name = this.window.name;
        const ok = await LightningConfirm.open({
            message: `Restore org automation from ${name}? Automations changed since the snapshot are left as they are.`,
            label: 'Restore now', theme: 'warning'
        });
        if (!ok) { return; }
        this.busy = true;
        try {
            let result = await restoreNow({ snapshotName: name, force: false });
            if (result !== 'accepted') {
                const held = JSON.parse(result);
                const force = await LightningConfirm.open({
                    message: `${held.detail}\n\nRestore anyway? Running batches finish with org automation on.`,
                    label: 'Batches are still running', theme: 'error'
                });
                if (!force) { return; }
                result = await restoreNow({ snapshotName: name, force: true });
            }
            this.toast('Restore started', `${name} is being restored. This panel updates when it is done.`, 'success');
            await this.load();
        } catch (e) {
            this.toast('Restore not started', (e && e.body && e.body.message) || String(e), 'error');
        } finally {
            this.busy = false;
        }
    }

    toast(title, message, variant) {
        this.dispatchEvent(new ShowToastEvent({ title, message, variant }));
    }
}
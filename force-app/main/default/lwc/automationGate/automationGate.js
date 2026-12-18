// Phase 44 (D-213, D-216): call before Migrate Selected / Retry Failed (quotes and contracts).
// Reads the service's automation preview. Switch off -> true at once, no modal. Switch on -> the confirmation modal,
// true only when the user confirms. A preview failure throws, so the caller's catch shows it and no batch starts.
import getPreview from '@salesforce/apex/AutomationSettingsController.getPreview';
import AutomationConfirmModal from 'c/automationConfirmModal';

export async function confirmAutomation(actionLabel) {
    const preview = JSON.parse(await getPreview());
    if (!preview.enabled || preview.batchWill === 'automation_on') {
        return true;
    }
    const result = await AutomationConfirmModal.open({
        size: 'medium', label: 'Automation will be switched off', description: 'Automations switched off for this batch',
        preview, actionLabel
    });
    return result === 'confirm';
}

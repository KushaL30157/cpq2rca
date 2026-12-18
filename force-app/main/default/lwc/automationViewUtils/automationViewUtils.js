// Phase 44: display helpers shared by automationConfirmModal and automationSettingsModal.
// Keep this module free of imports: automationGate imports the confirm modal, so the modals must not import automationGate.
// Shared by both modals: the preview's components grouped for display.
export const ACTIONS = [
    { key: 'Deactivate', title: 'Switched off', hint: 'Off for the whole org while the batch runs, then restored.' },
    { key: 'Excluded', title: 'Excluded: stays on', hint: 'On the Automation Exclusion list.' },
    { key: 'Managed', title: 'Managed package: stays on', hint: 'Package automation cannot be switched off.' },
    { key: 'ReportOnly', title: 'Report only: stays on', hint: 'Listed for information (for example workflow rules).' }
];

export function groupComponents(components) {
    return ACTIONS.map((a) => {
        const rows = (components || []).filter((c) => c.action === a.key).map((c, i) => ({
            ...c, key: a.key + i + c.type + c.full_name, reasonText: c.reason || c.error || ''
        }));
        return { ...a, rows, count: rows.length, hasRows: rows.length > 0, label: a.title + ' (' + rows.length + ')' };
    });
}

export const SETUP_URL = '/lightning/setup/CustomMetadata/home';

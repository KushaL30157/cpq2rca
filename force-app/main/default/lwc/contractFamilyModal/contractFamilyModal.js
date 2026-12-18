// Phase 38 (D-157): the "View family" pop-up of the Contracts tab. View only: one CPQ contract with its original sale,
// its amendments in order (Amend 1..n) and its draft amendments, each with its quote, opportunity and order, and what
// the migration made of it in RCA. Loaded on every open (ContractMigrationController.getContractFamily, not cacheable).
import { api } from 'lwc';
import LightningModal from 'lightning/modal';
import getContractFamily from '@salesforce/apex/ContractMigrationController.getContractFamily';

const link = (id) => (id ? '/' + id : null);
const message = (e) => (e && e.body && e.body.message) || (e && e.message) || 'Unexpected error';

const badgeClass = (status) => {
    if (status === 'Succeeded') return 'mc-pill mc-pill--success';
    if (status === 'Failed' || status === 'Dispatch Failed') return 'mc-pill mc-pill--error';
    return 'mc-pill mc-pill--neutral';
};

const KIND = {
    Original: { chip: 'chip chip_original', dot: 'dot' },
    Amendment: { chip: 'chip chip_amendment', dot: 'dot' },
    Draft: { chip: 'chip chip_draft', dot: 'dot dot_draft' }
};

export default class ContractFamilyModal extends LightningModal {
    @api contractId;
    @api contractNumber;

    loading = true;
    errorMessage;
    family;

    connectedCallback() {
        this.load();
    }

    async load() {
        this.loading = true;
        this.errorMessage = null;
        try {
            this.family = await getContractFamily({ contractId: this.contractId });
        } catch (e) {
            this.errorMessage = message(e);
        } finally {
            this.loading = false;
        }
    }

    get title() {
        const c = this.family && this.family.contract;
        const number = (c && c.contractNumber) || this.contractNumber || '';
        return 'Contract ' + number + (c && c.testCase ? ' · ' + c.testCase : '');
    }

    get header() {
        const f = this.family;
        const c = f.contract;
        const status = c.migrationStatus || 'Not migrated';
        const detail = [c.stage, c.errorCode].filter((v) => v).join(' · ');
        const size = f.members.length;
        return {
            contractUrl: link(c.id),
            contractNumber: c.contractNumber,
            accountUrl: link(f.accountId),
            accountName: c.accountName,
            dates: (c.startDate || '…') + ' → ' + (c.endDate || '…'),
            size: size === 1 ? '1 family member' : size + ' family members',
            status,
            statusClass: badgeClass(status),
            detail,
            rcaUrl: link(c.rcaContractId),
            rcaLabel: f.rcaContractNumber || 'Open'
        };
    }

    get members() {
        return (this.family.members || []).map((m, i) => {
            const kind = KIND[m.kind] || KIND.Amendment;
            const draft = m.kind === 'Draft';
            const amount = m.orderTotal != null ? m.orderTotal : m.quoteNetAmount;
            return {
                ...m,
                key: m.quoteId + '-' + (m.orderId || i),
                date: m.orderDate || m.quoteStartDate || '',
                amount,
                hasAmount: amount != null,
                chipClass: kind.chip,
                dotClass: kind.dot,
                quoteUrl: link(m.quoteId),
                opportunityUrl: link(m.opportunityId),
                hasOpportunity: !!m.opportunityId,
                orderUrl: link(m.orderId),
                hasOrder: !!m.orderId,
                productsText: m.products || (m.orderId ? '—' : 'not ordered yet'),
                statusClass: badgeClass(m.migrationStatus),
                hasRca: !!m.rcaRecordId,
                rcaUrl: link(m.rcaRecordId),
                rcaLabel: (draft ? 'RCA quote ' : 'RCA order ') + (m.rcaRecordName || '')
            };
        });
    }

    handleRetry() {
        this.load();
    }

    handleClose() {
        this.close();
    }
}
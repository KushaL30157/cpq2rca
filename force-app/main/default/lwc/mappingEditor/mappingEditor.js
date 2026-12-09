// Phase 36 (D-152): add one custom mapping for an object pair. The service validates everything (Validate is a dry
// run; Save validates again and creates). The org and the requesting user are set by Apex, not here.
import { LightningElement, api } from 'lwc';
import getCandidates from '@salesforce/apex/MappingReviewController.getCandidates';
import validateMapping from '@salesforce/apex/MappingReviewController.validateMapping';
import createMapping from '@salesforce/apex/MappingReviewController.createMapping';

const FIELD_COPY = 'Field Copy';
const CONSTANT = 'Constant';

const message = (e) => (e && e.body && e.body.message) || (e && e.message) || 'Unexpected error';

const describe = (c) => {
    if (!c) return '';
    const parts = [`${c.name} · ${c.type}`];
    if (c.length) parts.push(`${c.length} characters`);
    if (c.integerDigits !== undefined) parts.push(`${c.integerDigits} digits, ${c.scale} decimals`);
    if (c.picklistValues) {
        parts.push(`${c.restricted ? 'restricted ' : ''}values: ${c.picklistValues.slice(0, 8).join(', ')}${c.picklistValues.length > 8 ? ', …' : ''}`);
    }
    return parts.join(' · ');
};

const toOptions = (fields) => (fields || []).map((c) => ({ label: `${c.label} (${c.name})`, value: c.name, description: c.type }));

export default class MappingEditor extends LightningElement {
    @api pair;
    @api sourceObject;
    @api targetObject;

    typeOptions = [
        { label: 'Field copy', value: FIELD_COPY },
        { label: 'Constant', value: CONSTANT }
    ];
    mappingType = FIELD_COPY;
    sourceField;
    targetField;
    constantValue = '';
    description = '';
    sources = [];
    targets = [];
    issues = [];
    validMessage;
    loading = true;
    loadError;
    busy = false;

    connectedCallback() {
        this.loadCandidates();
    }

    async loadCandidates() {
        this.loading = true;
        try {
            const body = JSON.parse(await getCandidates({ pair: this.pair }));
            this.sources = body.sources || [];
            this.targets = body.targets || [];
        } catch (e) {
            this.loadError = message(e);
        } finally {
            this.loading = false;
        }
    }

    get isFieldCopy() {
        return this.mappingType === FIELD_COPY;
    }
    get sourceOptions() {
        return toOptions(this.sources);
    }
    get targetOptions() {
        return toOptions(this.targets);
    }
    get sourceInfo() {
        return describe(this.sources.find((c) => c.name === this.sourceField));
    }
    get targetInfo() {
        if (!this.targets.length) return 'No RCA field is available: grant the integration user edit access to the field first.';
        return describe(this.targets.find((c) => c.name === this.targetField));
    }

    clearResult() {
        this.issues = [];
        this.validMessage = undefined;
    }
    handleType(e) {
        this.mappingType = e.detail.value;
        this.clearResult();
    }
    handleSource(e) {
        this.sourceField = e.detail.value;
        this.clearResult();
    }
    handleTarget(e) {
        this.targetField = e.detail.value;
        this.clearResult();
    }
    handleConstant(e) {
        this.constantValue = e.detail.value;
        this.clearResult();
    }
    handleDescription(e) {
        this.description = e.detail.value;
    }

    payload() {
        return JSON.stringify({
            pair: this.pair,
            mappingType: this.mappingType,
            sourceField: this.isFieldCopy ? this.sourceField : null,
            targetField: this.targetField,
            constantValue: this.isFieldCopy ? null : this.constantValue,
            description: this.description
        });
    }

    showIssues(result) {
        this.issues = (result.issues || []).map((i, n) => ({ ...i, key: `${i.rule}-${n}` }));
    }

    async handleValidate() {
        this.busy = true;
        this.clearResult();
        try {
            const result = JSON.parse(await validateMapping({ mappingJson: this.payload() }));
            if (result.ok) {
                const value = result.resolved && result.resolved.constantValue;
                this.validMessage = 'Valid.' + (value !== undefined && value !== this.constantValue ? ` The constant is stored as "${value}".` : '');
            } else {
                this.showIssues(result);
            }
        } catch (e) {
            this.issues = [{ key: 'error', rule: 'ERROR', message: message(e) }];
        } finally {
            this.busy = false;
        }
    }

    async handleSave() {
        this.busy = true;
        this.clearResult();
        try {
            const result = JSON.parse(await createMapping({ mappingJson: this.payload() }));
            if (result.ok) {
                this.dispatchEvent(new CustomEvent('saved', { detail: result.mapping }));
            } else {
                this.showIssues(result);
            }
        } catch (e) {
            this.issues = [{ key: 'error', rule: 'ERROR', message: message(e) }];
        } finally {
            this.busy = false;
        }
    }

    handleCancel() {
        this.dispatchEvent(new CustomEvent('cancel'));
    }
}

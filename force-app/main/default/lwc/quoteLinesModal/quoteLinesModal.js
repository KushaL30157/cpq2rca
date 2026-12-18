// Phase 40 (D-162): the "View lines" pop-up of the Quotes tab. View only: the CPQ lines of one quote, ramp lines first
// (one block per year, or one column per year with the toggle), then the regular lines as a bundle tree. Loaded on
// every open (MigrationConsoleController.getQuoteLines, not cacheable); the grouping is done here.
import { api } from 'lwc';
import LightningModal from 'lightning/modal';
import LOCALE from '@salesforce/i18n/locale';
import getQuoteLines from '@salesforce/apex/MigrationConsoleController.getQuoteLines';

const NO_INDEX = 'No segment index';
const message = (e) => (e && e.body && e.body.message) || (e && e.message) || 'Unexpected error';
const plural = (n, one, many) => n + ' ' + (n === 1 ? one : many);

const AMOUNT = new Intl.NumberFormat(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const QTY = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 4 });
const amount = (v) => (v === null || v === undefined ? '—' : AMOUNT.format(v));
const qty = (v) => (v === null || v === undefined ? '—' : QTY.format(v));
const sum = (lines) => lines.reduce((s, l) => s + (l.netTotal || 0), 0);
const byNumber = (a, b) => (a.lineNumber ?? Number.MAX_VALUE) - (b.lineNumber ?? Number.MAX_VALUE);

// the quote lines grouped for display: ramp years, the year-columns matrix, the regular bundle tree
function buildView(lines) {
    const byId = new Map(lines.map((l) => [l.id, l]));
    const productOf = (id) => {
        const p = byId.get(id);
        return p ? p.productCode || p.productName : null;
    };
    const ramp = lines.filter((l) => l.isRamp);
    const regular = lines.filter((l) => !l.isRamp);

    // series = segment key, numbered by their first line number
    const seriesKeys = [];
    [...ramp].sort(byNumber).forEach((l) => {
        const k = l.segmentKey || '';
        if (!seriesKeys.includes(k)) {
            seriesKeys.push(k);
        }
    });
    const multi = seriesKeys.length > 1;
    const seriesNo = (l) => seriesKeys.indexOf(l.segmentKey || '') + 1;
    const rampNote = (l) => [multi ? 'Series ' + seriesNo(l) : null, l.dimensionName ? 'MDQ ' + l.dimensionName : null,
        l.requiredById && productOf(l.requiredById) ? 'in bundle ' + productOf(l.requiredById) : null].filter((v) => v).join(' · ');

    // years = segment index; a ramp line without one goes into a last block
    const indexes = [...new Set(ramp.map((l) => (l.segmentIndex === null || l.segmentIndex === undefined ? NO_INDEX : l.segmentIndex)))]
        .sort((a, b) => (a === NO_INDEX ? 1 : b === NO_INDEX ? -1 : a - b));
    const years = indexes.map((idx) => {
        const yl = ramp.filter((l) => (l.segmentIndex ?? NO_INDEX) === idx)
            .sort((a, b) => byNumber(a, b) || seriesNo(a) - seriesNo(b));
        const starts = yl.map((l) => l.startDate).filter((v) => v).sort();
        const ends = yl.map((l) => l.endDate).filter((v) => v).sort();
        const label = yl.find((l) => l.segmentLabel);
        return {
            key: 'y-' + idx,
            title: idx === NO_INDEX ? NO_INDEX : (label ? label.segmentLabel : 'Year ' + idx),
            period: (starts[0] || '…') + ' → ' + (ends[ends.length - 1] || '…'),
            count: plural(yl.length, 'line', 'lines'),
            subtotal: amount(sum(yl)),
            lines: yl.map((l) => ({
                key: l.id,
                lineNumber: l.lineNumber,
                product: l.productCode || l.productName,
                productName: l.productName,
                note: rampNote(l),
                quantity: qty(l.quantity),
                listPrice: amount(l.listPrice),
                discount: l.discount ? qty(l.discount) + '%' : '—',
                netUnitPrice: amount(l.netUnitPrice),
                netTotal: amount(l.netTotal),
                group: l.groupName || '—'
            }))
        };
    });

    const matrixRows = seriesKeys.map((k) => {
        const sl = ramp.filter((l) => (l.segmentKey || '') === k);
        const first = [...sl].sort(byNumber)[0];
        return {
            key: 's-' + k,
            product: first.productCode || first.productName,
            note: rampNote(first),
            total: amount(sum(sl)),
            cells: indexes.map((idx) => {
                const cl = sl.filter((l) => (l.segmentIndex ?? NO_INDEX) === idx);
                const one = cl.length === 1 ? cl[0] : null;
                return {
                    key: k + '-' + idx,
                    total: cl.length ? amount(sum(cl)) : '—',
                    detail: one ? qty(one.quantity) + ' × ' + amount(one.netUnitPrice) : (cl.length > 1 ? plural(cl.length, 'line', 'lines') : '')
                };
            })
        };
    });

    // regular lines as a tree: roots (no parent, or a parent outside the regular lines), then their options
    const regularIds = new Set(regular.map((l) => l.id));
    const ordered = [];
    const seen = new Set();
    const add = (l, depth) => {
        if (seen.has(l.id)) {
            return;
        }
        seen.add(l.id);
        const parent = productOf(l.requiredById);
        let note = '';
        if (depth > 0 && parent) {
            note = 'option of ' + parent;
        } else if (parent) {
            note = 'in bundle ' + parent;
        }
        ordered.push({
            key: l.id,
            lineNumber: l.lineNumber,
            product: l.productCode || l.productName,
            productName: l.productName,
            note,
            indentStyle: 'padding-left: ' + depth * 1.25 + 'rem',
            chargeType: l.chargeType || '—',
            billingFrequency: l.billingFrequency || '—',
            dates: l.endDate ? (l.startDate || '…') + ' → ' + l.endDate : l.startDate || '—',
            quantity: qty(l.quantity),
            listPrice: amount(l.listPrice),
            discount: l.discount ? qty(l.discount) + '%' : '—',
            netUnitPrice: amount(l.netUnitPrice),
            netTotal: amount(l.netTotal),
            group: l.groupName || '—'
        });
        regular.filter((c) => c.requiredById === l.id).sort(byNumber).forEach((c) => add(c, depth + 1));
    };
    regular.filter((l) => !l.requiredById || !regularIds.has(l.requiredById)).sort(byNumber).forEach((l) => add(l, 0));
    regular.filter((l) => !seen.has(l.id)).sort(byNumber).forEach((l) => add(l, 0));   // a broken parent chain

    return {
        isEmpty: lines.length === 0,
        hasRamp: ramp.length > 0,
        hasRegular: regular.length > 0,
        rampSummary: plural(seriesKeys.length, 'series', 'series') + ' · ' + plural(years.length, 'year', 'years') + ' · '
            + plural(ramp.length, 'line', 'lines'),
        years,
        matrixHead: years.map((y) => ({ key: 'h-' + y.key, title: y.title, period: y.period })),
        matrixRows,
        rampTotal: amount(sum(ramp)),
        regularTitle: ramp.length ? 'Regular lines' : 'Quote lines',
        regularSummary: plural(regular.length, 'line', 'lines'),
        regular: ordered,
        regularTotal: amount(sum(regular))
    };
}

export default class QuoteLinesModal extends LightningModal {
    @api quoteId;
    @api quoteName;
    @api testCase;

    loading = true;
    errorMessage;
    view;
    layout = 'years';   // Year blocks by default on every open

    connectedCallback() {
        this.load();
    }

    async load() {
        this.loading = true;
        this.errorMessage = null;
        try {
            this.view = buildView(await getQuoteLines({ quoteId: this.quoteId }));
        } catch (e) {
            this.errorMessage = message(e);
        } finally {
            this.loading = false;
        }
    }

    get title() {
        return 'Quote lines: ' + (this.quoteName || '');
    }

    get isYears() {
        return this.layout === 'years';
    }

    get isMatrix() {
        return this.layout === 'matrix';
    }

    get yearsVariant() {
        return this.isYears ? 'brand' : 'neutral';
    }

    get matrixVariant() {
        return this.isMatrix ? 'brand' : 'neutral';
    }

    // UI only: the layout switch styled like the console's segmented controls
    get yearsBtnClass() {
        return 'mc-switch__btn' + (this.isYears ? ' mc-switch__btn--on' : '');
    }

    get matrixBtnClass() {
        return 'mc-switch__btn' + (this.isMatrix ? ' mc-switch__btn--on' : '');
    }

    get yearsPressed() {
        return this.isYears ? 'true' : 'false';
    }

    get matrixPressed() {
        return this.isMatrix ? 'true' : 'false';
    }

    handleShowYears() {
        this.layout = 'years';
    }

    handleShowMatrix() {
        this.layout = 'matrix';
    }

    handleRetry() {
        this.load();
    }

    handleClose() {
        this.close();
    }
}
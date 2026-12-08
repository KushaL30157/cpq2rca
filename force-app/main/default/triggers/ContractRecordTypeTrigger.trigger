/** Phase 29b: every Contract gets the record type that selects its view (CPQ or RCA page + layout). */
trigger ContractRecordTypeTrigger on Contract (before insert, before update) {
    ContractRecordType.assign(Trigger.new);
}

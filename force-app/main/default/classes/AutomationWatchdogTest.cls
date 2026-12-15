@IsTest
private class AutomationWatchdogTest {
    static Automation_Snapshot__c snap(String status, Datetime leaseExpires, Datetime lastAlert, Id batchId) {
        return new Automation_Snapshot__c(Status__c = status, Lease_Expires_At__c = leaseExpires,
            Last_Alert_At__c = lastAlert, Opened_By_Batch__c = batchId);
    }

    @IsTest
    static void alertsOnlyOnWindowsLeftOpen() {
        Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Migration', Status__c = 'In Progress',
            Requested_By__c = UserInfo.getUserId());
        insert b;
        Datetime past = System.now().addMinutes(-30);
        Datetime future = System.now().addMinutes(30);
        Automation_Snapshot__c expired = snap('Active Window', past, null, b.Id);
        Automation_Snapshot__c alive = snap('Active Window', future, null, b.Id);
        Automation_Snapshot__c restoringExpired = snap('Restoring', past, null, null);
        Automation_Snapshot__c failed = snap('Restore Failed', future, null, null);
        Automation_Snapshot__c drifted = snap('Drifted', null, null, null);
        Automation_Snapshot__c restored = snap('Restored', past, null, null);
        Automation_Snapshot__c verified = snap('Verified', past, null, null);
        Automation_Snapshot__c alertedRecently = snap('Restore Failed', past, System.now().addMinutes(-10), null);
        Automation_Snapshot__c alertedLongAgo = snap('Restore Failed', past, System.now().addMinutes(-61), null);
        List<Automation_Snapshot__c> all = new List<Automation_Snapshot__c>{ expired, alive, restoringExpired, failed,
            drifted, restored, verified, alertedRecently, alertedLongAgo };
        insert all;

        Test.startTest();
        Set<Id> alerted = new Set<Id>(AutomationWatchdog.run());
        Test.stopTest();

        Assert.areEqual(new Set<Id>{ expired.Id, restoringExpired.Id, failed.Id, drifted.Id, alertedLongAgo.Id }, alerted);
        Map<Id, Automation_Snapshot__c> got = new Map<Id, Automation_Snapshot__c>(
            [SELECT Id, Last_Alert_At__c FROM Automation_Snapshot__c]);
        for (Id i : alerted) {
            Assert.isNotNull(got.get(i).Last_Alert_At__c, 'alert time recorded');
        }
        Assert.isNull(got.get(alive.Id).Last_Alert_At__c);
        Assert.isNull(got.get(restored.Id).Last_Alert_At__c);
        Assert.isNull(got.get(verified.Id).Last_Alert_At__c);

        // the next run within the interval sends nothing
        Assert.areEqual(0, AutomationWatchdog.run().size());
    }

    @IsTest
    static void nothingDueSendsNothing() {
        insert snap('Restored', System.now().addMinutes(-30), null, null);
        Assert.areEqual(0, AutomationWatchdog.run().size());
    }

    @IsTest
    static void messageNamesTheSnapshotAndTheWaysToRestore() {
        Automation_Snapshot__c s = snap('Active Window', System.now().addMinutes(-5), null, null);
        insert s;
        s = [SELECT Id, Name, Status__c, Lease_Expires_At__c, Deactivated_Count__c FROM Automation_Snapshot__c WHERE Id = :s.Id];
        Assert.isTrue(AutomationWatchdog.title(s).contains(s.Name));
        String body = AutomationWatchdog.body(s);
        Assert.isTrue(body.contains('lease expired'));
        Assert.isTrue(body.contains('restore --snapshot ' + s.Name));
        Assert.isTrue(body.contains('Phase-41-Operations-Guide.md'), 'points to the operations guide');
        s.Status__c = 'Drifted';
        Assert.isTrue(AutomationWatchdog.body(s).contains('waiting for a decision'));
    }

    @IsTest
    static void schedulesFourJobsAndUnschedules() {
        Test.startTest();
        List<Id> ids = AutomationWatchdog.scheduleEvery15Minutes();
        Assert.areEqual(4, ids.size());
        Assert.areEqual(4, [SELECT COUNT() FROM CronTrigger WHERE CronJobDetail.Name LIKE 'Automation Watchdog :%']);
        Assert.areEqual(4, AutomationWatchdog.unschedule());
        Test.stopTest();
    }

    @IsTest
    static void scheduledExecutionRuns() {
        insert snap('Drifted', null, null, null);
        Test.startTest();
        System.schedule('Automation Watchdog test', '0 0 0 1 1 ? 2099', new AutomationWatchdog());
        new AutomationWatchdog().execute(null);
        Test.stopTest();
        Assert.isNotNull([SELECT Last_Alert_At__c FROM Automation_Snapshot__c LIMIT 1].Last_Alert_At__c);
    }
}

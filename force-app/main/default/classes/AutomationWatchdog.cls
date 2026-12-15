/**
 * Phase 41 (D-165): watchdog for automation windows. It only ALERTS; restoring is done by the migration service, its
 * command-line tool or the manual runbook (Phase 41 design, section 8), never from here.
 *
 * A snapshot is due for an alert when org automation may still be switched off and nothing is taking care of it:
 *  - Deactivating, Active Window or Restoring, and its lease has expired (the service stopped its heartbeat), or
 *  - Restore Failed or Drifted (it waits for a person).
 * Each due snapshot gets one bell notification (Automation Window Alert) to the users with the Migration_Admin
 * permission set and the user who requested the batch that opened the window; then no more than one per
 * ALERT_INTERVAL_MINUTES.
 *
 * Runs as a system job (without sharing): it reads every snapshot and writes only Last_Alert_At__c.
 * Schedule with AutomationWatchdog.scheduleEvery15Minutes() (Apex cron has no minute step, so it makes 4 jobs).
 */
public without sharing class AutomationWatchdog implements Schedulable {
    public static final Integer ALERT_INTERVAL_MINUTES = 60;
    public static final Set<String> LEASED = new Set<String>{ 'Deactivating', 'Active Window', 'Restoring' };
    public static final Set<String> WAITING = new Set<String>{ 'Restore Failed', 'Drifted' };
    public static final String JOB_PREFIX = 'Automation Watchdog :';
    public static final String NOTIFICATION_TYPE = 'Automation_Window_Alert';

    public void execute(SchedulableContext ctx) {
        run();
    }

    /** Sends the alerts that are due; returns the snapshots it alerted on. */
    public static List<Id> run() {
        Datetime now = System.now();
        Datetime quietSince = now.addMinutes(-ALERT_INTERVAL_MINUTES);
        List<Automation_Snapshot__c> due = new List<Automation_Snapshot__c>();
        for (Automation_Snapshot__c s : [
            SELECT Id, Name, Status__c, Lease_Expires_At__c, Last_Alert_At__c, Deactivated_Count__c,
                   Opened_By_Batch__r.Requested_By__c
            FROM Automation_Snapshot__c
            WHERE (Status__c IN :LEASED AND Lease_Expires_At__c < :now) OR Status__c IN :WAITING
            ORDER BY CreatedDate
            LIMIT 200
        ]) {
            if (s.Last_Alert_At__c == null || s.Last_Alert_At__c <= quietSince) {
                due.add(s);
            }
        }
        if (due.isEmpty()) {
            return new List<Id>();
        }

        Id typeId = [SELECT Id FROM CustomNotificationType WHERE DeveloperName = :NOTIFICATION_TYPE LIMIT 1].Id;
        Set<String> admins = adminIds();
        List<Id> alerted = new List<Id>();
        for (Automation_Snapshot__c s : due) {
            Set<String> to = new Set<String>(admins);
            if (s.Opened_By_Batch__r != null && s.Opened_By_Batch__r.Requested_By__c != null) {
                to.add(s.Opened_By_Batch__r.Requested_By__c);
            }
            if (to.isEmpty()) {
                to.add(UserInfo.getUserId());
            }
            Messaging.CustomNotification n = new Messaging.CustomNotification();
            n.setNotificationTypeId(typeId);
            n.setTargetId(s.Id);
            n.setTitle(title(s));
            n.setBody(body(s));
            n.send(to);
            s.Last_Alert_At__c = now;
            alerted.add(s.Id);
        }
        update due;
        return alerted;
    }

    @TestVisible
    static String title(Automation_Snapshot__c s) {
        return 'Org automation may still be switched off (' + s.Name + ', ' + s.Status__c + ')';
    }

    @TestVisible
    static String body(Automation_Snapshot__c s) {
        String why = LEASED.contains(s.Status__c)
            ? 'The migration service stopped renewing the window (lease expired ' + String.valueOf(s.Lease_Expires_At__c) + ').'
            : 'The window is waiting for a decision.';
        Decimal off = s.Deactivated_Count__c == null ? 0 : s.Deactivated_Count__c;
        return why + ' ' + off.intValue() + ' automation(s) recorded as switched off. Restore: "Restore now" in the Migration '
            + 'Console, or "python -m app.automation.cli restore --snapshot ' + s.Name + '", or the manual runbook '
            + '(docs/phases/Phase-41-Operations-Guide.md: what to do in each case).';
    }

    static Set<String> adminIds() {
        Set<String> ids = new Set<String>();
        for (PermissionSetAssignment a : [
            SELECT AssigneeId FROM PermissionSetAssignment
            WHERE PermissionSet.Name = 'Migration_Admin' AND Assignee.IsActive = true
        ]) {
            ids.add(a.AssigneeId);
        }
        return ids;
    }

    /** Schedules the watchdog every 15 minutes (4 hourly jobs); returns the CronTrigger Ids. */
    public static List<Id> scheduleEvery15Minutes() {
        List<Id> ids = new List<Id>();
        for (String minute : new List<String>{ '00', '15', '30', '45' }) {
            ids.add(System.schedule(JOB_PREFIX + minute, '0 ' + minute + ' * * * ?', new AutomationWatchdog()));
        }
        return ids;
    }

    /** Removes the watchdog jobs; returns how many were removed. */
    public static Integer unschedule() {
        Integer n = 0;
        for (CronTrigger t : [SELECT Id FROM CronTrigger WHERE CronJobDetail.Name LIKE :(JOB_PREFIX + '%')]) {
            System.abortJob(t.Id);
            n++;
        }
        return n;
    }
}

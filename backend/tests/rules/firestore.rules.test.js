import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { after, before, test } from "node:test";
import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
} from "@firebase/rules-unit-testing";
import {
  collection,
  deleteDoc,
  doc,
  getDoc,
  getDocs,
  setDoc,
  updateDoc,
} from "firebase/firestore";

const projectId = "demo-campusloop-emulator";
const emulatorHost = process.env.FIRESTORE_EMULATOR_HOST ?? "127.0.0.1:8080";
const [host, portText] = emulatorHost.split(":");
const rules = await readFile(
  new URL("../../firestore.rules", import.meta.url),
  "utf8",
);

let testEnvironment;

before(async () => {
  testEnvironment = await initializeTestEnvironment({
    projectId,
    firestore: {
      host,
      port: Number(portText),
      rules,
    },
  });
});

after(async () => {
  await testEnvironment?.cleanup();
});

const protectedPaths = [
  "users/rules-test-user",
  "campuses/rules-test-campus",
  "campus_codes/rules-test-code",
  "campus_assignment_audit/rules-test-audit",
  "audit_logs/rules-test-audit",
  "queues/rules-test-queue",
  "queue_entries/rules-test-entry",
  "queue_counters/rules-test-counter",
  "queue_active_entries/rules-test-active",
  "events/rules-test-event",
  "events/rules-test-event/registrations/rules-test-user",
  "event_audit_logs/rules-test-audit",
  "notifications/rules-test-notification",
  "notification_preferences/rules-test-user",
  "notification_deliveries/rules-test-delivery",
  "notification_outbox/rules-test-job",
  "user_devices/rules-test-device",
  "lost_found_reports/rules-test-report",
  "lost_found_claims/rules-test-claim",
  "lost_found_audit_logs/rules-test-audit",
  "announcements/rules-test-announcement",
  "announcement_audit_logs/rules-test-audit",
];

const userRoles = [
  { uid: "rules-student", role: "STUDENT", campusId: "campus-a" },
  { uid: "rules-faculty", role: "FACULTY", campusId: "campus-a" },
  { uid: "rules-admin", role: "ADMIN", campusId: "campus-a" },
];

test("unauthenticated clients cannot read or write protected documents", async () => {
  const db = testEnvironment.unauthenticatedContext().firestore();

  for (const path of protectedPaths) {
    const reference = doc(db, path);
    await assertFails(getDoc(reference));
    await assertFails(setDoc(reference, { clientWrite: true }));
    await assertFails(deleteDoc(reference));
  }
});

test("student, faculty, and admin clients cannot access protected collections", async () => {
  for (const identity of userRoles) {
    const db = testEnvironment
      .authenticatedContext(identity.uid, {
        role: identity.role,
        campusId: identity.campusId,
        status: "ACTIVE",
      })
      .firestore();

    for (const path of protectedPaths) {
      const reference = doc(db, path);
      await assertFails(getDoc(reference));
      await assertFails(setDoc(reference, { clientWrite: true }));
      await assertFails(deleteDoc(reference));
    }

    await assertFails(getDocs(collection(db, "users")));
    await assertFails(getDocs(collection(db, "queues")));
    await assertFails(getDocs(collection(db, "events")));
    await assertFails(getDocs(collection(db, "notifications")));
    await assertFails(getDocs(collection(db, "lost_found_reports")));
  }
});

test("users cannot self-assign protected profile fields or cross campuses", async () => {
  const uid = `rules-profile-${crypto.randomUUID()}`;
  const profilePath = `users/${uid}`;

  await testEnvironment.withSecurityRulesDisabled(async (context) => {
    await setDoc(doc(context.firestore(), profilePath), {
      uid,
      role: "STUDENT",
      campusId: "campus-a",
      status: "ACTIVE",
    });
  });

  try {
    for (const identity of userRoles) {
      const db = testEnvironment
        .authenticatedContext(uid, {
          role: identity.role,
          campusId: identity.campusId,
          status: "ACTIVE",
        })
        .firestore();
      const profile = doc(db, profilePath);

      await assertFails(getDoc(profile));
      await assertFails(updateDoc(profile, { role: "ADMIN" }));
      await assertFails(updateDoc(profile, { campusId: "campus-b" }));
      await assertFails(
        getDoc(doc(db, "queues/another-campus-queue")),
      );
      await assertFails(
        getDoc(doc(db, "events/another-campus-event")),
      );
    }
  } finally {
    await testEnvironment.withSecurityRulesDisabled(async (context) => {
      await deleteDoc(doc(context.firestore(), profilePath));
    });
  }
});

test("rules-disabled setup can access data while clients remain denied", async () => {
  const path = `users/rules-backend-${crypto.randomUUID()}`;
  const contents = {
    uid: path.split("/")[1],
    role: "ADMIN",
    campusId: "campus-a",
  };

  await testEnvironment.withSecurityRulesDisabled(async (context) => {
    const reference = doc(context.firestore(), path);
    await assertSucceeds(setDoc(reference, contents));
    await assertSucceeds(getDoc(reference));
    await deleteDoc(reference);
  });

  const studentDb = testEnvironment
    .authenticatedContext("rules-student", { role: "STUDENT" })
    .firestore();
  await assertFails(getDoc(doc(studentDb, path)));
});

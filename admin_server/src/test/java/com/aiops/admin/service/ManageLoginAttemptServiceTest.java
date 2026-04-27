package com.aiops.admin.service;

import com.aiops.admin.config.AiOpsProperties;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ManageLoginAttemptServiceTest {

    @Test
    void locksSourceAfterThresholdFailuresAndUnlocksAfterWindow() {
        MutableClock clock = new MutableClock(Instant.parse("2026-04-27T00:00:00Z"));
        ManageLoginAttemptService service = new ManageLoginAttemptService(props(2, 30), clock);

        service.recordFailure("10.0.0.1");
        assertFalse(service.isLocked("10.0.0.1"));

        service.recordFailure("10.0.0.1");
        assertTrue(service.isLocked("10.0.0.1"));

        clock.plusSeconds(31);
        assertFalse(service.isLocked("10.0.0.1"));
    }

    @Test
    void successResetsFailureState() {
        MutableClock clock = new MutableClock(Instant.parse("2026-04-27T00:00:00Z"));
        ManageLoginAttemptService service = new ManageLoginAttemptService(props(2, 30), clock);

        service.recordFailure("10.0.0.2");
        service.recordSuccess("10.0.0.2");
        service.recordFailure("10.0.0.2");

        assertFalse(service.isLocked("10.0.0.2"));
    }

    private static AiOpsProperties props(int attempts, int lockSeconds) {
        AiOpsProperties p = new AiOpsProperties();
        p.getManage().setLoginMaxAttempts(attempts);
        p.getManage().setLoginLockSeconds(lockSeconds);
        return p;
    }

    private static final class MutableClock extends Clock {
        private Instant instant;

        private MutableClock(Instant instant) {
            this.instant = instant;
        }

        @Override
        public ZoneId getZone() {
            return ZoneId.of("UTC");
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return instant;
        }

        void plusSeconds(long seconds) {
            instant = instant.plusSeconds(seconds);
        }
    }
}

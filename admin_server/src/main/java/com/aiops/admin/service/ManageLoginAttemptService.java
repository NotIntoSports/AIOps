package com.aiops.admin.service;

import com.aiops.admin.config.AiOpsProperties;
import org.springframework.stereotype.Service;

import java.time.Clock;
import java.time.Instant;
import java.util.concurrent.ConcurrentHashMap;

@Service
public class ManageLoginAttemptService {

    private final AiOpsProperties aiOpsProperties;
    private final Clock clock;
    private final ConcurrentHashMap<String, AttemptState> states = new ConcurrentHashMap<>();

    public ManageLoginAttemptService(AiOpsProperties aiOpsProperties) {
        this(aiOpsProperties, Clock.systemUTC());
    }

    ManageLoginAttemptService(AiOpsProperties aiOpsProperties, Clock clock) {
        this.aiOpsProperties = aiOpsProperties;
        this.clock = clock;
    }

    public boolean isLocked(String sourceKey) {
        String key = normalizeKey(sourceKey);
        AttemptState state = states.get(key);
        if (state == null) {
            return false;
        }
        if (state.lockedUntil == null) {
            return false;
        }
        Instant now = Instant.now(clock);
        Instant until = state.lockedUntil;
        if (until.isAfter(now)) {
            return true;
        }
        states.remove(key, state);
        return false;
    }

    public long lockRemainingSeconds(String sourceKey) {
        String key = normalizeKey(sourceKey);
        AttemptState state = states.get(key);
        if (state == null || state.lockedUntil == null) {
            return 0;
        }
        Instant now = Instant.now(clock);
        if (!state.lockedUntil.isAfter(now)) {
            states.remove(key, state);
            return 0;
        }
        return Math.max(1, state.lockedUntil.getEpochSecond() - now.getEpochSecond());
    }

    public void recordSuccess(String sourceKey) {
        states.remove(normalizeKey(sourceKey));
    }

    public void recordFailure(String sourceKey) {
        String key = normalizeKey(sourceKey);
        Instant now = Instant.now(clock);
        int maxAttempts = Math.max(1, aiOpsProperties.getManage().getLoginMaxAttempts());
        int lockSeconds = Math.max(10, aiOpsProperties.getManage().getLoginLockSeconds());

        states.compute(key, (_k, state) -> {
            AttemptState next = state != null ? state : new AttemptState();
            if (next.lockedUntil != null && next.lockedUntil.isAfter(now)) {
                return next;
            }
            next.lockedUntil = null;
            next.failures = next.failures + 1;
            if (next.failures >= maxAttempts) {
                next.failures = 0;
                next.lockedUntil = now.plusSeconds(lockSeconds);
            }
            return next;
        });
    }

    private static String normalizeKey(String sourceKey) {
        String key = sourceKey != null ? sourceKey.trim() : "";
        return key.isEmpty() ? "unknown" : key;
    }

    private static final class AttemptState {
        private int failures;
        private Instant lockedUntil;
    }
}

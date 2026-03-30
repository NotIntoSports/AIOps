package com.aiops.admin.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class HeartbeatResponse {
    private boolean ok;
    private long tokenBalance;
    private long usedTokens;
    private long totalQuota;
    private long lifetimeUsedTokens;
    private String expiryAt;
    private boolean revoked;
    /** True when total quota is exhausted (usedTokens >= totalQuota). */
    private boolean quotaExhausted;
    private String serverMinClientVersion;
    private boolean versionMismatch;
    private String versionMessage;
}

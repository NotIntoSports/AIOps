package com.aiops.admin.service;

import com.aiops.admin.config.AiOpsProperties;
import com.aiops.admin.config.PublicBaseUrlService;
import com.aiops.admin.dto.AuthRequest;
import com.aiops.admin.dto.AuthResponse;
import com.aiops.admin.dto.HeartbeatRequest;
import com.aiops.admin.dto.HeartbeatResponse;
import com.aiops.admin.entity.AuthCode;
import com.aiops.admin.entity.ModelUsageStat;
import com.aiops.admin.repo.AuthCodeRepository;
import com.aiops.admin.repo.ModelUsageStatRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.UUID;

@Service
@RequiredArgsConstructor
public class AuthCodeService {

    private final AuthCodeRepository authCodeRepository;
    private final ModelUsageStatRepository modelUsageStatRepository;
    private final AiOpsProperties properties;
    private final PublicBaseUrlService publicBaseUrlService;

    @Transactional
    public String generateEncodedAuthPack(long totalQuota, int validityHours) {
        String uuid = UUID.randomUUID().toString();
        int defH = Math.max(1, properties.getAuthCode().getDefaultValidityHours());
        int maxH = Math.max(1, properties.getAuthCode().getMaxValidityHours());
        int h = validityHours > 0 ? validityHours : defH;
        h = Math.min(maxH, Math.max(1, h));
        Instant expiryDate = Instant.now().plus(h, ChronoUnit.HOURS);
        AuthCode row = AuthCode.builder()
                .code(uuid)
                .totalQuota(totalQuota)
                .expiryDate(expiryDate)
                .status("ACTIVE")
                .usedTokens(0)
                .build();
        authCodeRepository.save(row);
        return encodeAuthPack(uuid);
    }

    public String encodeAuthPack(String licenseId) {
        String payload = publicBaseUrlService.effectiveBaseUrl() + "|" + licenseId.trim();
        return Base64.getEncoder().encodeToString(payload.getBytes(StandardCharsets.UTF_8));
    }

    public long remainingTokens(AuthCode ac) {
        return Math.max(0, ac.getTotalQuota() - ac.getUsedTokens());
    }

    public boolean isQuotaExhausted(AuthCode ac) {
        return remainingTokens(ac) <= 0;
    }

    @Transactional
    public AuthResponse authenticate(AuthRequest req) {
        String minV = properties.getClient().getMinVersion();
        return authCodeRepository.findByCode(req.getLicenseId().trim())
                .map(ac -> doAuth(ac, req, minV))
                .orElseGet(() -> AuthResponse.builder()
                        .ok(false)
                        .message("Unknown license")
                        .tokenBalance(0)
                        .status("UNKNOWN")
                        .serverMinClientVersion(minV)
                        .build());
    }

    private AuthResponse doAuth(AuthCode ac, AuthRequest req, String minV) {
        if ("REVOKED".equalsIgnoreCase(ac.getStatus())) {
            return fillAuthUsage(AuthResponse.builder()
                    .ok(false)
                    .message("revoked")
                    .tokenBalance(remainingTokens(ac))
                    .status("REVOKED")
                    .serverMinClientVersion(minV), ac)
                    .build();
        }
        if ("QUOTA_EXHAUSTED".equalsIgnoreCase(ac.getStatus()) || isQuotaExhausted(ac)) {
            return fillAuthUsage(AuthResponse.builder()
                    .ok(false)
                    .message("quota_exhausted")
                    .tokenBalance(0)
                    .status("QUOTA_EXHAUSTED")
                    .serverMinClientVersion(minV), ac)
                    .build();
        }
        if (!Instant.now().isBefore(ac.getExpiryDate())) {
            return fillAuthUsage(AuthResponse.builder()
                    .ok(false)
                    .message("expired")
                    .tokenBalance(0)
                    .status("EXPIRED")
                    .serverMinClientVersion(minV), ac)
                    .build();
        }
        String mac = normalizeMac(req.getMac());
        if (ac.getBindMac() == null || ac.getBindMac().isBlank()) {
            ac.setBindMac(mac);
        } else if (!normalizeMac(ac.getBindMac()).equalsIgnoreCase(mac)) {
            return fillAuthUsage(AuthResponse.builder()
                    .ok(false)
                    .message("MAC mismatch")
                    .tokenBalance(remainingTokens(ac))
                    .status("MAC_MISMATCH")
                    .serverMinClientVersion(minV), ac)
                    .build();
        }
        ac.setLastComputerName(req.getComputerName());
        ac.setLastIp(req.getLocalIp());
        ac.setLastHeartbeat(Instant.now());
        authCodeRepository.save(ac);
        return fillAuthUsage(AuthResponse.builder()
                .ok(true)
                .message("OK")
                .tokenBalance(remainingTokens(ac))
                .status(ac.getStatus())
                .serverMinClientVersion(minV), ac)
                .build();
    }

    @Transactional
    public HeartbeatResponse heartbeat(HeartbeatRequest req) {
        String minV = properties.getClient().getMinVersion();
        var opt = authCodeRepository.findByCode(req.getLicenseId().trim());
        if (opt.isEmpty()) {
            return HeartbeatResponse.builder()
                    .ok(false)
                    .revoked(true)
                    .quotaExhausted(false)
                    .tokenBalance(0)
                    .usedTokens(0)
                    .totalQuota(0)
                    .lifetimeUsedTokens(0)
                    .expiryAt(null)
                    .serverMinClientVersion(minV)
                    .versionMismatch(false)
                    .build();
        }
        AuthCode ac = opt.get();
        if (!Instant.now().isBefore(ac.getExpiryDate())) {
            return fillHeartbeatUsage(HeartbeatResponse.builder()
                    .ok(false)
                    .revoked(true)
                    .quotaExhausted(false)
                    .tokenBalance(0)
                    .serverMinClientVersion(minV)
                    .versionMismatch(false), ac)
                    .build();
        }
        if ("REVOKED".equalsIgnoreCase(ac.getStatus())) {
            return fillHeartbeatUsage(HeartbeatResponse.builder()
                    .ok(false)
                    .revoked(true)
                    .quotaExhausted(false)
                    .tokenBalance(remainingTokens(ac))
                    .serverMinClientVersion(minV)
                    .versionMismatch(false), ac)
                    .build();
        }
        if ("QUOTA_EXHAUSTED".equalsIgnoreCase(ac.getStatus())) {
            return fillHeartbeatUsage(HeartbeatResponse.builder()
                    .ok(false)
                    .revoked(false)
                    .quotaExhausted(true)
                    .tokenBalance(0)
                    .serverMinClientVersion(minV)
                    .versionMismatch(false), ac)
                    .build();
        }
        if (ac.getBindMac() == null || ac.getBindMac().isBlank()) {
            return fillHeartbeatUsage(HeartbeatResponse.builder()
                    .ok(false)
                    .revoked(true)
                    .quotaExhausted(false)
                    .tokenBalance(0)
                    .serverMinClientVersion(minV)
                    .versionMismatch(false), ac)
                    .build();
        }
        if (!normalizeMac(ac.getBindMac()).equalsIgnoreCase(normalizeMac(req.getMac()))) {
            return fillHeartbeatUsage(HeartbeatResponse.builder()
                    .ok(false)
                    .revoked(true)
                    .quotaExhausted(false)
                    .tokenBalance(0)
                    .serverMinClientVersion(minV)
                    .versionMismatch(false), ac)
                    .build();
        }
        boolean versionOk = compareVersion(req.getClientVersion(), minV) >= 0;
        ac.setLastHeartbeat(Instant.now());
        if (isQuotaExhausted(ac) && !"REVOKED".equalsIgnoreCase(ac.getStatus())) {
            ac.setStatus("QUOTA_EXHAUSTED");
        }
        authCodeRepository.save(ac);
        boolean quotaExhausted = isQuotaExhausted(ac);
        long bal = remainingTokens(ac);
        return fillHeartbeatUsage(HeartbeatResponse.builder()
                .ok(!quotaExhausted)
                .revoked(false)
                .quotaExhausted(quotaExhausted)
                .tokenBalance(bal)
                .serverMinClientVersion(minV)
                .versionMismatch(!versionOk)
                .versionMessage(versionOk ? null : "请下载最新版 EXE"), ac)
                .build();
    }

    /**
     * WebSocket client (EXE) handshake: same MAC binding and quota rules as REST, without throwing.
     */
    @Transactional(readOnly = true)
    public boolean isValidOpsClient(String licenseId, String mac) {
        try {
            requireUsable(licenseId, mac);
            return true;
        } catch (IllegalStateException e) {
            return false;
        }
    }

    @Transactional(readOnly = true)
    public AuthCode requireUsable(String licenseId, String mac) {
        AuthCode ac = authCodeRepository.findByCode(licenseId.trim())
                .orElseThrow(() -> new IllegalStateException("INVALID_LICENSE"));
        if ("REVOKED".equalsIgnoreCase(ac.getStatus())) {
            throw new IllegalStateException("REVOKED");
        }
        if ("QUOTA_EXHAUSTED".equalsIgnoreCase(ac.getStatus())) {
            throw new IllegalStateException("QUOTA_EXHAUSTED");
        }
        if (!Instant.now().isBefore(ac.getExpiryDate())) {
            throw new IllegalStateException("EXPIRED");
        }
        if (!normalizeMac(ac.getBindMac()).equalsIgnoreCase(normalizeMac(mac))) {
            throw new IllegalStateException("MAC_MISMATCH");
        }
        if (isQuotaExhausted(ac)) {
            throw new IllegalStateException("QUOTA_EXHAUSTED");
        }
        return ac;
    }

    /** Pinned AI provider DB id for this license, or null to use global failover order. */
    @Transactional(readOnly = true)
    public Long findPinnedAiProviderId(String licenseId) {
        if (licenseId == null || licenseId.isBlank()) {
            return null;
        }
        return authCodeRepository.findByCode(licenseId.trim())
                .map(AuthCode::getPinnedAiProviderId)
                .orElse(null);
    }

    @Transactional
    public void recordUsage(String licenseId, int totalTokens) {
        recordUsage(licenseId, totalTokens, null, null);
    }

    @Transactional
    public void recordUsage(String licenseId, int totalTokens, String providerName, String providerModel) {
        AuthCode ac = authCodeRepository.findByCode(licenseId.trim()).orElse(null);
        if (ac == null) {
            return;
        }
        long add = (long) totalTokens;
        long next = ac.getUsedTokens() + add;
        ac.setLifetimeUsedTokens(ac.getLifetimeUsedTokens() + add);
        if (ac.getTotalQuota() > 0 && next >= ac.getTotalQuota()) {
            ac.setUsedTokens(ac.getTotalQuota());
            if (!"REVOKED".equalsIgnoreCase(ac.getStatus())) {
                ac.setStatus("QUOTA_EXHAUSTED");
            }
        } else {
            ac.setUsedTokens(next);
        }
        if (providerName != null && !providerName.isBlank()) {
            ac.setLastAiProvider(providerName.trim());
        }
        if (providerModel != null && !providerModel.isBlank()) {
            ac.setLastAiModel(providerModel.trim());
        }
        if ((providerName != null && !providerName.isBlank()) || (providerModel != null && !providerModel.isBlank())) {
            ac.setLastAiUsedAt(Instant.now());
        }
        authCodeRepository.save(ac);

        String p = providerName != null ? providerName.trim() : "";
        String m = providerModel != null ? providerModel.trim() : "";
        if (add > 0 && !p.isBlank() && !m.isBlank()) {
            ModelUsageStat stat = modelUsageStatRepository.findByProviderNameAndModelName(p, m)
                    .orElseGet(() -> ModelUsageStat.builder().providerName(p).modelName(m).build());
            stat.setTotalTokens(stat.getTotalTokens() + add);
            stat.setRequestCount(stat.getRequestCount() + 1);
            stat.setLastUsedAt(Instant.now());
            modelUsageStatRepository.save(stat);
        }
    }

    public long getRemainingBalance(String licenseId) {
        return authCodeRepository.findByCode(licenseId != null ? licenseId.trim() : "")
                .map(this::remainingTokens)
                .orElse(0L);
    }

    private static String normalizeMac(String mac) {
        if (mac == null) {
            return "";
        }
        return mac.replace(":", "").replace("-", "").toUpperCase();
    }

    private static AuthResponse.AuthResponseBuilder fillAuthUsage(AuthResponse.AuthResponseBuilder b, AuthCode ac) {
        return b.usedTokens(ac.getUsedTokens())
                .totalQuota(ac.getTotalQuota())
                .lifetimeUsedTokens(ac.getLifetimeUsedTokens())
                .expiryAt(ac.getExpiryDate() != null ? ac.getExpiryDate().toString() : null);
    }

    private static HeartbeatResponse.HeartbeatResponseBuilder fillHeartbeatUsage(HeartbeatResponse.HeartbeatResponseBuilder b, AuthCode ac) {
        return b.usedTokens(ac.getUsedTokens())
                .totalQuota(ac.getTotalQuota())
                .lifetimeUsedTokens(ac.getLifetimeUsedTokens())
                .expiryAt(ac.getExpiryDate() != null ? ac.getExpiryDate().toString() : null);
    }

    private static int compareVersion(String clientVersion, String serverMin) {
        if (clientVersion == null || clientVersion.isBlank()) {
            return -1;
        }
        int[] c = parseParts(clientVersion);
        int[] s = parseParts(serverMin);
        for (int i = 0; i < 3; i++) {
            int d = Integer.compare(c[i], s[i]);
            if (d != 0) {
                return d;
            }
        }
        return 0;
    }

    private static int[] parseParts(String v) {
        String[] p = v.trim().split("\\.");
        int[] out = new int[]{0, 0, 0};
        for (int i = 0; i < Math.min(3, p.length); i++) {
            try {
                out[i] = Integer.parseInt(p[i].replaceAll("[^0-9]", ""));
            } catch (NumberFormatException ignored) {
                out[i] = 0;
            }
        }
        return out;
    }
}

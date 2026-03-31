package com.aiops.admin.web;

import com.aiops.admin.dto.*;
import com.aiops.admin.service.AdminErrorLogService;
import com.aiops.admin.service.AuthCodeService;
import com.aiops.admin.service.MultiProviderRelayService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
@RequiredArgsConstructor
public class ClientApiController {

    private final AuthCodeService authCodeService;
    private final MultiProviderRelayService multiProviderRelayService;
    private final AdminErrorLogService adminErrorLogService;

    @PostMapping("/auth")
    public ResponseEntity<AuthResponse> auth(@Valid @RequestBody AuthRequest req) {
        AuthResponse res = authCodeService.authenticate(req);
        if (!res.isOk()) {
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED).body(res);
        }
        return ResponseEntity.ok(res);
    }

    @PostMapping("/heartbeat")
    public ResponseEntity<HeartbeatResponse> heartbeat(@Valid @RequestBody HeartbeatRequest req) {
        HeartbeatResponse res = authCodeService.heartbeat(req);
        if (res.isRevoked() || res.isQuotaExhausted() || !res.isOk()) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).body(res);
        }
        return ResponseEntity.ok(res);
    }

    @PostMapping("/v1/chat")
    public ResponseEntity<ChatResponse> chat(@Valid @RequestBody ChatRequest req) {
        try {
            authCodeService.requireUsable(req.getLicenseId(), req.getMac());
        } catch (IllegalStateException e) {
            return unauthorizedChat(e.getMessage());
        }
        Long pin = authCodeService.findPinnedAiProviderId(req.getLicenseId());
        MultiProviderRelayService.RelayResult relay = multiProviderRelayService.chatCompletionsWithFailover(
                req.getMessages(),
                req.getModel(),
                pin
        );
        if (!relay.ok()) {
            adminErrorLogService.recordError(
                    "RELAY_CHAT",
                    req.getLicenseId(),
                    relay.errorMessage(),
                    pin != null ? "pinnedProviderId=" + pin : null
            );
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY).body(
                    ChatResponse.builder()
                            .ok(false)
                            .message(relay.errorMessage())
                            .tokenBalance(authCodeService.getRemainingBalance(req.getLicenseId()))
                            .build()
            );
        }
        UsageDto usage = relay.usage() != null ? relay.usage() : UsageDto.builder()
                .promptTokens(0).completionTokens(0).totalTokens(0).build();
        int total = Math.max(usage.getTotalTokens(), usage.getPromptTokens() + usage.getCompletionTokens());
        if (total > 0) {
            authCodeService.recordUsage(req.getLicenseId(), total, relay.providerName(), relay.providerModel());
        }
        int toolCalls = relay.toolCalls() != null ? relay.toolCalls().size() : 0;
        adminErrorLogService.recordInfo(
                "RELAY_CHAT",
                req.getLicenseId(),
                String.format(
                        "ok provider=%s model=%s totalTokens=%d toolCalls=%d",
                        relay.providerName() != null ? relay.providerName() : "-",
                        relay.providerModel() != null ? relay.providerModel() : "-",
                        total,
                        toolCalls
                ),
                pin != null ? "pinnedProviderId=" + pin : null
        );
        return ResponseEntity.ok(
                ChatResponse.builder()
                        .ok(true)
                        .content(relay.content())
                        .toolCalls(relay.toolCalls())
                        .usage(usage)
                        .tokenBalance(authCodeService.getRemainingBalance(req.getLicenseId()))
                        .build()
        );
    }

    @PostMapping("/v1/vision")
    public ResponseEntity<VisionResponse> vision(@Valid @RequestBody VisionRequest req) {
        try {
            authCodeService.requireUsable(req.getLicenseId(), req.getMac());
        } catch (IllegalStateException e) {
            return unauthorizedVision(e.getMessage());
        }
        Long pin = authCodeService.findPinnedAiProviderId(req.getLicenseId());
        MultiProviderRelayService.RelayResult relay = multiProviderRelayService.visionWithFailover(
                req.getImageBase64(),
                req.getPrompt(),
                req.getModel(),
                pin
        );
        if (!relay.ok()) {
            adminErrorLogService.recordError(
                    "RELAY_VISION",
                    req.getLicenseId(),
                    relay.errorMessage(),
                    pin != null ? "pinnedProviderId=" + pin : null
            );
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY).body(
                    VisionResponse.builder()
                            .ok(false)
                            .message(relay.errorMessage())
                            .tokenBalance(authCodeService.getRemainingBalance(req.getLicenseId()))
                            .build()
            );
        }
        UsageDto usage = relay.usage() != null ? relay.usage() : UsageDto.builder()
                .promptTokens(0).completionTokens(0).totalTokens(0).build();
        int total = Math.max(usage.getTotalTokens(), usage.getPromptTokens() + usage.getCompletionTokens());
        if (total > 0) {
            authCodeService.recordUsage(req.getLicenseId(), total, relay.providerName(), relay.providerModel());
        }
        adminErrorLogService.recordInfo(
                "RELAY_VISION",
                req.getLicenseId(),
                String.format(
                        "ok provider=%s model=%s totalTokens=%d",
                        relay.providerName() != null ? relay.providerName() : "-",
                        relay.providerModel() != null ? relay.providerModel() : "-",
                        total
                ),
                pin != null ? "pinnedProviderId=" + pin : null
        );
        return ResponseEntity.ok(
                VisionResponse.builder()
                        .ok(true)
                        .content(relay.content())
                        .usage(usage)
                        .tokenBalance(authCodeService.getRemainingBalance(req.getLicenseId()))
                        .build()
        );
    }

    private ResponseEntity<ChatResponse> unauthorizedChat(String code) {
        String msg = switch (code) {
            case "REVOKED" -> "revoked";
            case "MAC_MISMATCH" -> "MAC mismatch";
            case "EXPIRED" -> "expired";
            case "QUOTA_EXHAUSTED" -> "quota_exhausted";
            default -> "Unauthorized";
        };
        return ResponseEntity.status(HttpStatus.FORBIDDEN).body(
                ChatResponse.builder().ok(false).message(msg).build()
        );
    }

    private ResponseEntity<VisionResponse> unauthorizedVision(String code) {
        String msg = switch (code) {
            case "REVOKED" -> "revoked";
            case "MAC_MISMATCH" -> "MAC mismatch";
            case "EXPIRED" -> "expired";
            case "QUOTA_EXHAUSTED" -> "quota_exhausted";
            default -> "Unauthorized";
        };
        return ResponseEntity.status(HttpStatus.FORBIDDEN).body(
                VisionResponse.builder().ok(false).message(msg).build()
        );
    }
}

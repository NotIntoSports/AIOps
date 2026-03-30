package com.aiops.admin.web;

import com.aiops.admin.wan.WanOpsService;
import com.aiops.admin.wan.WanSecretUtil;
import com.aiops.admin.wan.dto.WanPipelineApiRequest;
import com.aiops.admin.wan.dto.WanSshApiRequest;
import com.aiops.admin.wan.dto.WanWebVerifyApiRequest;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

/**
 * Public-WAN ops (TLS via same origin as /manage). SSH + Playwright run on the admin JVM; never persist secrets.
 */
@RestController
@RequestMapping("/manage/api/wan-ops")
@RequiredArgsConstructor
public class WanOpsApiController {

    private final WanOpsService wanOpsService;
    private final ManagePrincipalVerifier managePrincipalVerifier;

    @PostMapping("/ssh")
    public ResponseEntity<Map<String, Object>> ssh(
            @Valid @RequestBody WanSshApiRequest req,
            HttpSession session,
            HttpServletRequest request
    ) {
        if (!managePrincipalVerifier.authenticated(request, session)) {
            return ResponseEntity.status(401).body(Map.of("ok", false, "message", "manage_auth_required"));
        }
        char[] pw = WanSecretUtil.toChars(req.password());
        try {
            return ResponseEntity.ok(wanOpsService.ssh(req.host(), portOrDefault(req.port()), req.username(), pw, req.command()));
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(Map.of("ok", false, "message", e.getMessage()));
        } catch (Exception e) {
            return ResponseEntity.status(502).body(Map.of("ok", false, "message", e.getMessage()));
        } finally {
            WanSecretUtil.wipe(pw);
        }
    }

    @PostMapping("/web-verify")
    public ResponseEntity<Map<String, Object>> webVerify(
            @Valid @RequestBody WanWebVerifyApiRequest req,
            HttpSession session,
            HttpServletRequest request
    ) {
        if (!managePrincipalVerifier.authenticated(request, session)) {
            return ResponseEntity.status(401).body(Map.of("ok", false, "message", "manage_auth_required"));
        }
        try {
            int tout = req.timeoutMs() != null && req.timeoutMs() > 0 ? req.timeoutMs() : 30_000;
            return ResponseEntity.ok(wanOpsService.webVerify(req.url(), tout));
        } catch (Exception e) {
            return ResponseEntity.status(502).body(Map.of("ok", false, "message", e.getMessage()));
        }
    }

    @PostMapping("/pipeline")
    public ResponseEntity<Map<String, Object>> pipeline(
            @Valid @RequestBody WanPipelineApiRequest req,
            HttpSession session,
            HttpServletRequest request
    ) {
        if (!managePrincipalVerifier.authenticated(request, session)) {
            return ResponseEntity.status(401).body(Map.of("ok", false, "message", "manage_auth_required"));
        }
        char[] pw = WanSecretUtil.toChars(req.password());
        try {
            int tout = req.verifyTimeoutMs() != null && req.verifyTimeoutMs() > 0 ? req.verifyTimeoutMs() : 30_000;
            Map<String, Object> body = wanOpsService.pipeline(
                    req.host(),
                    portOrDefault(req.port()),
                    req.username(),
                    pw,
                    req.sshCommand(),
                    req.verifyUrl() != null ? req.verifyUrl().trim() : "",
                    tout
            );
            return ResponseEntity.ok(body);
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(Map.of("ok", false, "message", e.getMessage()));
        } catch (Exception e) {
            return ResponseEntity.status(502).body(Map.of("ok", false, "message", e.getMessage()));
        } finally {
            WanSecretUtil.wipe(pw);
        }
    }

    private static int portOrDefault(int port) {
        return port > 0 && port <= 65535 ? port : 22;
    }
}

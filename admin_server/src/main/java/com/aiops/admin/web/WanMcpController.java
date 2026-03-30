package com.aiops.admin.web;

import com.aiops.admin.wan.WanOpsService;
import com.aiops.admin.wan.dto.WanMcpInvokeBody;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * MCP-style tool bridge for WAN ops (JSON over HTTPS). Same auth as manage console.
 */
@RestController
@RequestMapping("/manage/api/wan-mcp")
@RequiredArgsConstructor
public class WanMcpController {

    private final WanOpsService wanOpsService;
    private final ManagePrincipalVerifier managePrincipalVerifier;

    @GetMapping("/tools")
    public ResponseEntity<?> tools(HttpSession session, HttpServletRequest request) {
        if (!managePrincipalVerifier.authenticated(request, session)) {
            return ResponseEntity.status(401).build();
        }
        LinkedHashMap<String, Object> body = new LinkedHashMap<>();
        body.put("protocol", "aiops-wan-mcp-v1");
        body.put("tools", wanOpsService.toolDescriptors());
        return ResponseEntity.ok(body);
    }

    @PostMapping("/invoke")
    public ResponseEntity<Map<String, Object>> invoke(
            @Valid @RequestBody WanMcpInvokeBody body,
            HttpSession session,
            HttpServletRequest request
    ) {
        if (!managePrincipalVerifier.authenticated(request, session)) {
            return ResponseEntity.status(401).body(Map.of("ok", false, "message", "manage_auth_required"));
        }
        try {
            Map<String, Object> result = wanOpsService.invokeTool(body.tool(), body.arguments());
            LinkedHashMap<String, Object> out = new LinkedHashMap<>();
            out.put("ok", true);
            out.put("tool", body.tool());
            out.put("result", result);
            return ResponseEntity.ok(out);
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(Map.of("ok", false, "message", e.getMessage()));
        } catch (Exception e) {
            return ResponseEntity.status(502).body(Map.of("ok", false, "message", e.getMessage()));
        }
    }
}

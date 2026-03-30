package com.aiops.admin.web;

import com.aiops.admin.config.AiOpsProperties;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Component;

import java.nio.charset.StandardCharsets;
import java.util.Base64;

@Component
@RequiredArgsConstructor
public class ManagePrincipalVerifier {

    private final AiOpsProperties aiOpsProperties;

    public boolean authenticated(HttpServletRequest request, HttpSession session) {
        if (session != null && Boolean.TRUE.equals(session.getAttribute("MANAGE_AUTH"))) {
            return true;
        }
        var m = aiOpsProperties.getManage();
        String configuredUser = m.getUsername() != null ? m.getUsername().trim() : "";
        String configuredPass = m.getPassword() != null ? m.getPassword() : "";
        if (configuredPass.isBlank() || configuredUser.isEmpty()) {
            return false;
        }
        if (matchesBasicAuth(request, configuredUser, configuredPass)) {
            return true;
        }
        String xu = request.getHeader("X-Admin-User");
        String xp = request.getHeader("X-Admin-Password");
        return xu != null && xp != null
                && configuredUser.equals(xu.trim())
                && configuredPass.equals(xp);
    }

    private static boolean matchesBasicAuth(HttpServletRequest request, String configuredUser, String configuredPass) {
        String h = request.getHeader("Authorization");
        if (h == null || !h.regionMatches(true, 0, "Basic ", 0, 6)) {
            return false;
        }
        try {
            String raw = new String(Base64.getDecoder().decode(h.substring(6).trim()), StandardCharsets.UTF_8);
            int idx = raw.indexOf(':');
            if (idx <= 0) {
                return false;
            }
            String u = raw.substring(0, idx);
            String p = raw.substring(idx + 1);
            return configuredUser.equals(u) && configuredPass.equals(p);
        } catch (IllegalArgumentException e) {
            return false;
        }
    }
}

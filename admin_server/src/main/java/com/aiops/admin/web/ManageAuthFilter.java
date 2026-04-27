package com.aiops.admin.web;

import com.aiops.admin.config.AiOpsProperties;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;
import lombok.RequiredArgsConstructor;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;

@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 20)
@RequiredArgsConstructor
public class ManageAuthFilter extends OncePerRequestFilter {

    private final AiOpsProperties aiOpsProperties;

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String p = request.getRequestURI();
        return !p.startsWith("/manage");
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain
    ) throws ServletException, IOException {
        String path = request.getRequestURI();
        var m = aiOpsProperties.getManage();
        String configuredUser = m.getUsername() != null ? m.getUsername().trim() : "";
        String configuredPass = m.getPassword() != null ? m.getPassword() : "";

        if (path.endsWith("/manage/logout")) {
            HttpSession s = request.getSession(false);
            if (s != null) {
                s.invalidate();
            }
            response.sendRedirect(request.getContextPath() + "/manage/login");
            return;
        }

        if (path.endsWith("/manage/login")) {
            filterChain.doFilter(request, response);
            return;
        }

        if (configuredPass.isBlank() || configuredUser.isEmpty()) {
            response.sendError(HttpServletResponse.SC_SERVICE_UNAVAILABLE,
                    "Configure ADMIN_USER / ADMIN_PASS (or aiops.manage.username / aiops.manage.password)");
            return;
        }

        if (matchesBasicAuth(request, configuredUser, configuredPass)) {
            filterChain.doFilter(request, response);
            return;
        }

        if (m.isAllowHeaderCredentials()) {
            String xu = request.getHeader("X-Admin-User");
            String xp = request.getHeader("X-Admin-Password");
            if (xu != null && xp != null
                    && secureEquals(configuredUser, xu.trim())
                    && secureEquals(configuredPass, xp)) {
                filterChain.doFilter(request, response);
                return;
            }
        }

        HttpSession session = request.getSession(false);
        if (session != null && Boolean.TRUE.equals(session.getAttribute("MANAGE_AUTH"))) {
            filterChain.doFilter(request, response);
            return;
        }

        response.sendRedirect(request.getContextPath() + "/manage/login");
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
            return secureEquals(configuredUser, u) && secureEquals(configuredPass, p);
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    private static boolean secureEquals(String expected, String actual) {
        byte[] a = (expected != null ? expected : "").getBytes(StandardCharsets.UTF_8);
        byte[] b = (actual != null ? actual : "").getBytes(StandardCharsets.UTF_8);
        return MessageDigest.isEqual(a, b);
    }
}

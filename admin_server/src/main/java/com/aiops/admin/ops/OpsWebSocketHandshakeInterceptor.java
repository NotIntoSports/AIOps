package com.aiops.admin.ops;

import com.aiops.admin.repo.AuthCodeRepository;
import com.aiops.admin.service.AuthCodeService;
import jakarta.servlet.http.HttpSession;
import lombok.RequiredArgsConstructor;
import org.springframework.http.server.ServerHttpRequest;
import org.springframework.http.server.ServerHttpResponse;
import org.springframework.http.server.ServletServerHttpRequest;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketHandler;
import org.springframework.web.socket.server.HandshakeInterceptor;

import java.util.Map;

@Component
@RequiredArgsConstructor
public class OpsWebSocketHandshakeInterceptor implements HandshakeInterceptor {

    private final AuthCodeService authCodeService;
    private final AuthCodeRepository authCodeRepository;

    @Override
    public boolean beforeHandshake(ServerHttpRequest request, ServerHttpResponse response,
                                   WebSocketHandler wsHandler, Map<String, Object> attributes) {
        if (!(request instanceof ServletServerHttpRequest servletReq)) {
            return false;
        }
        String path = servletReq.getServletRequest().getRequestURI();
        String licenseId = servletReq.getServletRequest().getParameter("licenseId");
        if (licenseId == null || licenseId.isBlank()) {
            return false;
        }
        licenseId = licenseId.trim();
        if (path != null && path.endsWith("/ops/ws/web")) {
            HttpSession httpSession = servletReq.getServletRequest().getSession(false);
            if (httpSession == null || !Boolean.TRUE.equals(httpSession.getAttribute("MANAGE_AUTH"))) {
                return false;
            }
            if (authCodeRepository.findByCode(licenseId).isEmpty()) {
                return false;
            }
            attributes.put(OpsRelayWebSocketHandler.ATTR_ROLE, OpsRelayWebSocketHandler.ROLE_WEB);
            attributes.put(OpsRelayWebSocketHandler.ATTR_LICENSE, licenseId);
            return true;
        }
        if (path != null && path.endsWith("/ops/ws/client")) {
            String mac = servletReq.getServletRequest().getParameter("mac");
            if (mac == null || mac.isBlank()) {
                return false;
            }
            if (!authCodeService.isValidOpsClient(licenseId, mac)) {
                return false;
            }
            attributes.put(OpsRelayWebSocketHandler.ATTR_ROLE, OpsRelayWebSocketHandler.ROLE_CLIENT);
            attributes.put(OpsRelayWebSocketHandler.ATTR_LICENSE, licenseId);
            return true;
        }
        return false;
    }

    @Override
    public void afterHandshake(ServerHttpRequest request, ServerHttpResponse response,
                               WebSocketHandler wsHandler, Exception exception) {
        // no-op
    }
}

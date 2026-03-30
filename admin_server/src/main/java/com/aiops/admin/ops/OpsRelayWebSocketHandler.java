package com.aiops.admin.ops;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.handler.TextWebSocketHandler;

/**
 * Dual-control tunnel: web UI and EXE share the same license id; messages are relayed peer-to-peer through the hub.
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class OpsRelayWebSocketHandler extends TextWebSocketHandler {

    public static final String ATTR_ROLE = "OPS_ROLE";
    public static final String ATTR_LICENSE = "OPS_LICENSE_ID";
    public static final String ROLE_WEB = "WEB";
    public static final String ROLE_CLIENT = "CLIENT";

    private final OpsRelaySessionHub hub;

    @Override
    public void afterConnectionEstablished(WebSocketSession session) throws Exception {
        String role = String.valueOf(session.getAttributes().getOrDefault(ATTR_ROLE, ""));
        String licenseId = String.valueOf(session.getAttributes().getOrDefault(ATTR_LICENSE, ""));
        if (licenseId.isBlank()) {
            session.close(CloseStatus.POLICY_VIOLATION.withReason("missing license"));
            return;
        }
        if (ROLE_WEB.equals(role)) {
            hub.addWeb(licenseId, session);
        } else if (ROLE_CLIENT.equals(role)) {
            hub.addClient(licenseId, session);
        } else {
            session.close(CloseStatus.POLICY_VIOLATION.withReason("bad role"));
        }
    }

    @Override
    protected void handleTextMessage(WebSocketSession session, TextMessage message) throws Exception {
        String role = String.valueOf(session.getAttributes().getOrDefault(ATTR_ROLE, ""));
        String licenseId = String.valueOf(session.getAttributes().getOrDefault(ATTR_LICENSE, ""));
        if (licenseId.isBlank()) {
            return;
        }
        String payload = message.getPayload();
        if (ROLE_WEB.equals(role)) {
            hub.relayWebToClients(licenseId, payload);
        } else if (ROLE_CLIENT.equals(role)) {
            hub.relayClientToWeb(licenseId, payload);
        }
    }

    @Override
    public void afterConnectionClosed(WebSocketSession session, CloseStatus status) {
        hub.remove(session);
    }

    @Override
    public void handleTransportError(WebSocketSession session, Throwable exception) {
        hub.remove(session);
    }
}

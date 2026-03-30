package com.aiops.admin.ops;

import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import java.io.IOException;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArraySet;

/**
 * Routes JSON text messages between browser operators and desktop clients for the same license UUID.
 */
@Slf4j
@Component
public class OpsRelaySessionHub {

    private final Map<String, CopyOnWriteArraySet<WebSocketSession>> webByLicense = new ConcurrentHashMap<>();
    private final Map<String, CopyOnWriteArraySet<WebSocketSession>> clientByLicense = new ConcurrentHashMap<>();

    public void addWeb(String licenseId, WebSocketSession session) {
        webByLicense.computeIfAbsent(normalize(licenseId), k -> new CopyOnWriteArraySet<>()).add(session);
    }

    public void addClient(String licenseId, WebSocketSession session) {
        clientByLicense.computeIfAbsent(normalize(licenseId), k -> new CopyOnWriteArraySet<>()).add(session);
    }

    public void remove(WebSocketSession session) {
        webByLicense.values().forEach(s -> s.remove(session));
        clientByLicense.values().forEach(s -> s.remove(session));
        webByLicense.entrySet().removeIf(e -> e.getValue().isEmpty());
        clientByLicense.entrySet().removeIf(e -> e.getValue().isEmpty());
    }

    /** Operator browser → EXE clients */
    public void relayWebToClients(String licenseId, String payload) {
        broadcast(clientByLicense.get(normalize(licenseId)), payload);
    }

    /** EXE → operator browsers */
    public void relayClientToWeb(String licenseId, String payload) {
        broadcast(webByLicense.get(normalize(licenseId)), payload);
    }

    private static void broadcast(Set<WebSocketSession> sessions, String payload) {
        if (sessions == null || sessions.isEmpty()) {
            return;
        }
        for (WebSocketSession s : sessions) {
            if (s == null || !s.isOpen()) {
                continue;
            }
            try {
                synchronized (s) {
                    s.sendMessage(new TextMessage(payload));
                }
            } catch (IOException e) {
                log.debug("ops relay send failed: {}", e.getMessage());
            }
        }
    }

    private static String normalize(String licenseId) {
        return licenseId == null ? "" : licenseId.trim();
    }
}

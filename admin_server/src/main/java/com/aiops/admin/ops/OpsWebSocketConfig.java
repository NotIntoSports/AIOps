package com.aiops.admin.ops;

import lombok.RequiredArgsConstructor;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.socket.config.annotation.EnableWebSocket;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

@Configuration
@EnableWebSocket
@RequiredArgsConstructor
public class OpsWebSocketConfig implements WebSocketConfigurer {

    private final OpsRelayWebSocketHandler opsRelayWebSocketHandler;
    private final OpsWebSocketHandshakeInterceptor opsWebSocketHandshakeInterceptor;

    @Override
    public void registerWebSocketHandlers(WebSocketHandlerRegistry registry) {
        registry.addHandler(opsRelayWebSocketHandler, "/ops/ws/web", "/ops/ws/client")
                .addInterceptors(opsWebSocketHandshakeInterceptor)
                .setAllowedOriginPatterns("*");
    }
}

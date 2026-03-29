package com.aiops.admin.config;

import com.aiops.admin.util.LocalIpv4Address;
import lombok.RequiredArgsConstructor;
import org.springframework.boot.web.servlet.context.ServletWebServerApplicationContext;
import org.springframework.stereotype.Service;

/**
 * 对外嵌入地址：若未配置 {@code aiops.public-base-url}，则使用本机局域网 IPv4 + 当前监听端口，
 * 便于客户端从其它机器访问；与管理员浏览器访问来源 IP 无关。
 */
@Service
@RequiredArgsConstructor
public class PublicBaseUrlService {

    private final AiOpsProperties properties;
    private final ServletWebServerApplicationContext servletContext;

    /**
     * 去掉尾部斜杠；未配置公网/自定义基址时返回本机局域网 IPv4 与当前监听端口组成的 http URL。
     */
    public String effectiveBaseUrl() {
        String c = properties.getPublicBaseUrl();
        if (c != null && !c.trim().isEmpty()) {
            return c.trim().replaceAll("/+$", "");
        }
        return buildAutoLocal();
    }

    private String buildAutoLocal() {
        String ip = LocalIpv4Address.primaryLanOrNull();
        if (ip == null) {
            ip = "127.0.0.1";
        }
        int port = servletContext.getWebServer().getPort();
        return "http://" + ip + ":" + port;
    }
}

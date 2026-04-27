package com.aiops.admin.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

@Data
@Component
@ConfigurationProperties(prefix = "aiops")
public class AiOpsProperties {

    /** 为空则运行时按本机局域网 IPv4 + server.port 自动生成嵌入地址；可设域名或固定 IP。 */
    private String publicBaseUrl = "";
    /** Local directory containing manifest.json and artifact files (zip). */
    private String runtimeRepoDir = "./runtime-repo";
    private Client client = new Client();
    private Manage manage = new Manage();
    /** 授权码默认有效期等策略（绑定 aiops.auth-code.*） */
    private AuthCodePolicy authCode = new AuthCodePolicy();

    @Data
    public static class Client {
        private String minVersion = "2.0";
    }

    @Data
    public static class AuthCodePolicy {
        /** 管理端生成表单默认有效时长（小时） */
        private int defaultValidityHours = 6;
        /** 手动可选最长时间（小时），默认最大 7 天（168 小时） */
        private int maxValidityHours = 168;
    }

    @Data
    public static class Manage {
        /** 管理后台登录用户名（浏览器或 Basic / X-Admin-User）。 */
        private String username = "admin";
        /** 管理后台登录密码（浏览器或 Basic / X-Admin-Password）。 */
        private String password = "";
        /** 是否允许通过 X-Admin-User / X-Admin-Password 进行管理端鉴权。 */
        private boolean allowHeaderCredentials = true;
        /** 连续登录失败多少次后临时锁定来源（按 IP 维度）。 */
        private int loginMaxAttempts = 6;
        /** 登录失败触发锁定后的持续时间（秒）。 */
        private int loginLockSeconds = 120;
        /**
         * 「运行日志 AI 分析」消耗的 TOKEN 计入该授权码（UUID，与客户端授权码同源表）。
         * 在管理台生成一条高额度专用码，将 UUID 填在此处；未配置则无法调用分析接口。
         */
        private String logAnalysisLicenseId = "";
    }
}

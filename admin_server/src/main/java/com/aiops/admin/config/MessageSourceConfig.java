package com.aiops.admin.config;

import org.springframework.context.MessageSource;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.support.ReloadableResourceBundleMessageSource;

import java.nio.charset.StandardCharsets;

/**
 * 使用 ReloadableResourceBundleMessageSource + classpath:messages，从 classpath 按文件加载 UTF-8 properties，
 * 在 dev 与 fat jar 下均稳定；JDK ResourceBundle 在部分环境下对 bundle 缓存/类加载器更敏感。
 */
@Configuration
public class MessageSourceConfig {

    @Bean
    public MessageSource messageSource() {
        ReloadableResourceBundleMessageSource ms = new ReloadableResourceBundleMessageSource();
        ms.setBasename("classpath:messages");
        ms.setDefaultEncoding(StandardCharsets.UTF_8.name());
        ms.setFallbackToSystemLocale(true);
        ms.setUseCodeAsDefaultMessage(false);
        ms.setCacheSeconds(0);
        return ms;
    }
}

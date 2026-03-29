package com.aiops.admin.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

@Data
public class AssetUpsertRequest {
    @NotBlank
    private String licenseId;
    @NotBlank
    private String mac;
    @NotBlank
    private String alias;
    @NotBlank
    private String ip;
    @NotNull
    private Integer port;
    @NotBlank
    private String username;
}

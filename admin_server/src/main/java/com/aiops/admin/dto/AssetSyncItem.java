package com.aiops.admin.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

@Data
public class AssetSyncItem {
    @NotBlank
    private String alias;
    @NotBlank
    private String ip;
    @NotNull
    private Integer port;
    @NotBlank
    private String username;
    /** Optional; when null/blank, stored password is cleared for that row. */
    private String password;
}

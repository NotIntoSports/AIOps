package com.aiops.admin.dto;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

@Data
public class ChatRequest {
    @NotBlank
    private String licenseId;
    @NotBlank
    private String mac;
    @NotNull
    private JsonNode messages;
    private String model;
}

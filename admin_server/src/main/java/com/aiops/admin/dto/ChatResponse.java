package com.aiops.admin.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.List;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class ChatResponse {
    private boolean ok;
    private String message;
    private String content;
    private List<ToolCallDto> toolCalls;
    private UsageDto usage;
    private long tokenBalance;
}

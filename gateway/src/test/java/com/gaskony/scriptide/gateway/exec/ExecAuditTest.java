package com.gaskony.scriptide.gateway.exec;

import com.inductiveautomation.ignition.common.audit.AuditRecord;
import com.inductiveautomation.ignition.gateway.audit.AuditManager;
import com.inductiveautomation.ignition.gateway.audit.AuditProfile;
import com.inductiveautomation.ignition.gateway.model.GatewayContext;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import static org.assertj.core.api.Assertions.assertThat;

/** The audit summary must identify a script without reproducing it. */
class ExecAuditTest {

    @Test
    @DisplayName("the summary carries a hash, never the source")
    void summaryNeverContainsTheSource() {
        String secret = "password = 'hunter2'\nprint password\n";
        String summary = ExecAudit.summarise(secret);

        // The whole point: an audit table is not a code store, and a credential
        // typed into the console must not be copied into it.
        assertThat(summary).doesNotContain("hunter2");
        assertThat(summary).doesNotContain("password");
        assertThat(summary).matches("sha256=[0-9a-f]{64} bytes=\\d+ lines=\\d+");
    }

    @Test
    @DisplayName("identical sources hash identically, different ones do not")
    void hashIdentifiesTheScript() {
        assertThat(ExecAudit.summarise("print 1\n")).isEqualTo(ExecAudit.summarise("print 1\n"));
        assertThat(ExecAudit.summarise("print 1\n")).isNotEqualTo(ExecAudit.summarise("print 2\n"));
    }

    @Test
    @DisplayName("byte length is measured in UTF-8, not characters")
    void lengthIsUtf8Bytes() {
        // A non-ASCII script must not under-report its size.
        String source = "x = 'café'\n";
        String summary = ExecAudit.summarise(source);
        int expected = source.getBytes(java.nio.charset.StandardCharsets.UTF_8).length;
        assertThat(summary).contains("bytes=" + expected);
        assertThat(expected).isGreaterThan(source.length());
    }

    @Test
    @DisplayName("a null or empty source is summarised rather than throwing")
    void handlesEmptyInput() {
        assertThat(ExecAudit.summarise(null)).contains("bytes=0").contains("lines=0");
        assertThat(ExecAudit.summarise("")).contains("bytes=0").contains("lines=0");
    }

    @Test
    @DisplayName("a change is audited under its own action with who, where and what — and no source")
    void changesAreAudited() throws Exception {
        GatewayContext context = mock(GatewayContext.class);
        AuditManager manager = mock(AuditManager.class);
        AuditProfile profile = mock(AuditProfile.class);
        when(context.getAuditManager()).thenReturn(manager);
        when(manager.getProfileForProject("Template")).thenReturn(profile);

        new ExecAudit(context).recordChange("alice", "10.0.0.7", "Template",
            "ignition/script-python/util/helpers", "MODIFY");

        ArgumentCaptor<AuditRecord> captured = ArgumentCaptor.forClass(AuditRecord.class);
        verify(profile).audit(captured.capture());
        AuditRecord record = captured.getValue();
        assertThat(record.getAction()).isEqualTo("script-ide-write");
        assertThat(record.getActionTarget()).isEqualTo("Template/ignition/script-python/util/helpers");
        assertThat(record.getActionValue()).isEqualTo("MODIFY");
        assertThat(record.getActor()).isEqualTo("alice");
        assertThat(record.getActorHost()).isEqualTo("10.0.0.7");
    }

    @Test
    @DisplayName("with no audit profile a change is logged and the caller is not troubled")
    void noProfileDoesNotThrow() throws Exception {
        GatewayContext context = mock(GatewayContext.class);
        AuditManager manager = mock(AuditManager.class);
        when(context.getAuditManager()).thenReturn(manager);

        new ExecAudit(context).recordChange("alice", "10.0.0.7", "Template", "x", "MODIFY");

        // Nothing to assert on: the point is that no exception reaches the caller.
        assertThat(manager.getGatewayAuditProfile()).isNull();
    }
}

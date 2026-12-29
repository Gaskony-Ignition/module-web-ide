package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonObject;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.gateway.dataroutes.RequestContext;
import com.inductiveautomation.ignition.gateway.model.GatewayContext;
import com.inductiveautomation.ignition.gateway.tags.model.GatewayTagManager;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.RETURNS_DEEP_STUBS;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class TagRouteHandlerTest {

    @Test
    @DisplayName("a create with no or an unknown collision policy aborts rather than overwriting")
    void unknownCollisionPolicyAborts() {
        assertThat(TagRouteHandler.collisionPolicy(null)).isEqualTo(CollisionPolicy.Abort);
        assertThat(TagRouteHandler.collisionPolicy("nonsense")).isEqualTo(CollisionPolicy.Abort);
    }

    @Test
    @DisplayName("a named collision policy is honoured whatever its case")
    void namedCollisionPolicyIsHonoured() {
        assertThat(TagRouteHandler.collisionPolicy("overwrite")).isEqualTo(CollisionPolicy.Overwrite);
        assertThat(TagRouteHandler.collisionPolicy("MergeOverwrite")).isEqualTo(CollisionPolicy.MergeOverwrite);
    }

    @Test
    @DisplayName("a copy into its own folder defaults to Rename, anything else to Abort, and a named policy wins")
    void moveCollisionDefaults() {
        assertThat(TagRouteHandler.moveCollisionPolicy(null, true)).isEqualTo(CollisionPolicy.Rename);
        assertThat(TagRouteHandler.moveCollisionPolicy(" ", false)).isEqualTo(CollisionPolicy.Abort);
        assertThat(TagRouteHandler.moveCollisionPolicy("Overwrite", true)).isEqualTo(CollisionPolicy.Overwrite);
    }

    @Test
    @DisplayName("a new tag name may not be blank, padded, or hold a path delimiter")
    void nameValidation() {
        assertThat(TagRouteHandler.validName("Pump_1")).isTrue();
        assertThat(TagRouteHandler.validName("Pump 1")).isTrue();
        assertThat(TagRouteHandler.validName(null)).isFalse();
        assertThat(TagRouteHandler.validName("  ")).isFalse();
        assertThat(TagRouteHandler.validName(" Pump")).isFalse();
        assertThat(TagRouteHandler.validName("a/b")).isFalse();
        assertThat(TagRouteHandler.validName("a[b")).isFalse();
        assertThat(TagRouteHandler.validName("a]b")).isFalse();
    }

    @Test
    @DisplayName("a signature is stable for equal text and differs when one character does")
    void signatureIsStable() {
        assertThat(TagRouteHandler.signature("{\"a\":1}")).isEqualTo(TagRouteHandler.signature("{\"a\":1}"))
            .hasSize(64);
        assertThat(TagRouteHandler.signature("{\"a\":1}")).isNotEqualTo(TagRouteHandler.signature("{\"a\":2}"));
    }

    @Test
    @DisplayName("a save may not rename or retype the tag")
    void identityChecks() {
        JsonObject same = TagRouteHandler.parseObject("{\"name\":\"T1\",\"tagType\":\"AtomicTag\"}");
        assertThat(TagRouteHandler.identityProblem(same, "T1", "AtomicTag")).isNull();
        assertThat(TagRouteHandler.identityProblem(same, "T2", "AtomicTag")).contains("rename");
        assertThat(TagRouteHandler.identityProblem(same, "T1", "Folder")).contains("type");
        assertThat(TagRouteHandler.identityProblem(new JsonObject(), "T1", "Folder")).isNull();
    }

    @Test
    @DisplayName("only a single JSON object parses as a configuration")
    void parseObjectRejectsOtherShapes() {
        assertThat(TagRouteHandler.parseObject("[1]")).isNull();
        assertThat(TagRouteHandler.parseObject("{oops")).isNull();
        assertThat(TagRouteHandler.parseObject("{}")).isNotNull();
    }

    @Test
    @DisplayName("the category key loses its i18n prefix and an unknown one is 'other'")
    void categories() {
        assertThat(TagRouteHandler.categoryOf("tags.editing.category.history")).isEqualTo("history");
        assertThat(TagRouteHandler.categoryOf("tags.editing.category.mystery")).isEqualTo("other");
        assertThat(TagRouteHandler.categoryOf(null)).isEqualTo("other");
    }

    @Test
    @DisplayName("default values serialise as plain JSON: enums by name, NaN as text")
    void plainValues() {
        assertThat(TagRouteHandler.plain(CollisionPolicy.Abort).getAsString()).isEqualTo("Abort");
        assertThat(TagRouteHandler.plain(Double.NaN).getAsString()).isEqualTo("NaN");
        assertThat(TagRouteHandler.plain(null).isJsonNull()).isTrue();
        assertThat(TagRouteHandler.plain(3).getAsInt()).isEqualTo(3);
    }

    @Test
    @DisplayName("local overrides sit over inherited values, merging nested objects and leaving both inputs alone")
    void mergeLaysLocalOverInherited() {
        JsonObject inherited = TagRouteHandler.parseObject("{\"engUnit\":\"m\",\"parameters\":{\"p1\":1,\"p2\":2}}");
        JsonObject local = TagRouteHandler.parseObject("{\"engUnit\":\"cm\",\"parameters\":{\"p1\":9}}");
        JsonObject merged = TagRouteHandler.merge(inherited, local);
        assertThat(merged.get("engUnit").getAsString()).isEqualTo("cm");
        assertThat(merged.getAsJsonObject("parameters").get("p1").getAsInt()).isEqualTo(9);
        assertThat(merged.getAsJsonObject("parameters").get("p2").getAsInt()).isEqualTo(2);
        assertThat(inherited.get("engUnit").getAsString()).isEqualTo("m");
    }

    @Test
    @DisplayName("a write result is read as a QualityCode (8.3) or from a record's quality() (2027)")
    void writeQualitiesAcceptsBothShapes() {
        com.inductiveautomation.ignition.common.model.values.QualityCode good =
            com.inductiveautomation.ignition.common.model.values.QualityCode.Good;
        record WriteResultLike(com.inductiveautomation.ignition.common.model.values.QualityCode quality) { }
        assertThat(TagRouteHandler.writeQualities(java.util.List.of(good))).containsExactly(good);
        assertThat(TagRouteHandler.writeQualities(java.util.List.of(new WriteResultLike(good)))).containsExactly(good);
        org.assertj.core.api.Assertions.assertThatThrownBy(() -> TagRouteHandler.writeQualities(java.util.List.of("x")))
            .isInstanceOf(IllegalStateException.class)
            .hasCauseInstanceOf(NoSuchMethodException.class);
    }

    @Test
    @DisplayName("a write whose result cannot be read is reported as outcome unknown, not as not written")
    void unreadableWriteResultIsOutcomeUnknown() throws java.io.IOException {
        assertThat(writeError(CompletableFuture.completedFuture(List.of("x"))))
            .contains("was sent, but its outcome is unknown", "java.lang.String")
            .doesNotContain("Could not write");
    }

    @Test
    @DisplayName("a write that gets no answer in time is reported as outcome unknown, not as not written")
    void timedOutWriteIsOutcomeUnknown() throws Exception {
        CompletableFuture<?> unanswered = mock(CompletableFuture.class);
        when(unanswered.get(anyLong(), any(TimeUnit.class))).thenThrow(new TimeoutException());

        assertThat(writeError(unanswered))
            .contains("was sent, but its outcome is unknown", "no answer in 10 s")
            .doesNotContain("Could not write");
    }

    /** Write a tag through the route with `answer` as the gateway's future; the 502's message. */
    private static String writeError(CompletableFuture<?> answer) throws java.io.IOException {
        GatewayContext context = mock(GatewayContext.class);
        GatewayTagManager manager = mock(GatewayTagManager.class);
        when(context.getTagManager()).thenReturn(manager);
        doReturn(answer).when(manager).writeAsync(anyList(), anyList(), any(SecurityContext.class));
        RequestContext req = mock(RequestContext.class, RETURNS_DEEP_STUBS);
        when(req.getRequest()).thenReturn(mock(HttpServletRequest.class));
        when(req.readBody()).thenReturn("{\"path\":\"[default]a\",\"value\":1}");
        HttpServletResponse resp = mock(HttpServletResponse.class);

        Object body = new TagRouteHandler(context, () -> null).write(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_GATEWAY);
        return ((JsonObject) body).get("error").getAsString();
    }
}

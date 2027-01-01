package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.tags.TagUtilities;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.config.TagConfigurationModel;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;
import com.inductiveautomation.ignition.common.model.values.BasicQualifiedValue;
import com.inductiveautomation.ignition.common.model.values.QualityCode;
import com.inductiveautomation.ignition.gateway.dataroutes.RequestContext;
import com.inductiveautomation.ignition.gateway.model.GatewayContext;
import com.inductiveautomation.ignition.gateway.tags.model.GatewayTagManager;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.MockedStatic;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.CALLS_REAL_METHODS;
import static org.mockito.Mockito.RETURNS_DEEP_STUBS;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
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
    @DisplayName("a whole number too big for a double is written to a tag digit for digit")
    void writtenValuesAreExact() {
        assertThat(TagRouteHandler.plainValue(new JsonPrimitive(new BigDecimal("9007199254740993")))).isEqualTo(9007199254740993L);
        assertThat(TagRouteHandler.plainValue(new JsonPrimitive(55))).isEqualTo(55);
        assertThat(TagRouteHandler.plainValue(new JsonPrimitive(4.5))).isEqualTo(4.5);
        assertThat(TagRouteHandler.plainValue(new JsonPrimitive(new BigDecimal("1e30")))).isEqualTo(1e30);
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

    @Test
    @DisplayName("a create that gets no answer in time is reported as outcome unknown")
    void timedOutCreateIsOutcomeUnknown() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        doReturn(unanswered()).when(provider).saveTagConfigsAsync(any(), any(CollisionPolicy.class));
        try (MockedStatic<TagUtilities> utilities = mockStatic(TagUtilities.class)) {
            utilities.when(() -> TagUtilities.toTagConfiguration(any(Object.class), any(TagPath.class)))
                .thenReturn(List.of());
            assertThat(mutationError(provider, "{\"basePath\":\"[default]f\",\"json\":\"{}\"}", TagRouteHandler::create))
                .contains("The create under '[default]f' was sent, but its outcome is unknown", "no answer in 30 s");
        }
    }

    @Test
    @DisplayName("a delete that gets no answer in time is reported as outcome unknown, naming what was not sent")
    void timedOutDeleteIsOutcomeUnknown() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        doReturn(unanswered()).when(provider).removeTagConfigsAsync(anyList(), any(SecurityContext.class));
        assertThat(mutationError(provider, "{\"paths\":[\"[default]a\",\"[default]b\"]}", TagRouteHandler::delete))
            .contains("The delete of '[default]a' was sent, but its outcome is unknown",
                "the paths after it were not sent");
    }

    @Test
    @DisplayName("a save that gets no answer in time is reported as outcome unknown")
    void timedOutSaveIsOutcomeUnknown() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        doReturn(CompletableFuture.completedFuture(List.of(mock(TagConfigurationModel.class))))
            .when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        doReturn(unanswered()).when(provider)
            .saveTagConfigsAsync(any(), any(CollisionPolicy.class), any(SecurityContext.class));
        String json = "{\"name\":\"a\",\"tagType\":\"AtomicTag\"}";
        try (MockedStatic<TagUtilities> utilities = mockStatic(TagUtilities.class)) {
            utilities.when(() -> TagUtilities.jsonToString(any())).thenReturn(json);
            utilities.when(() -> TagUtilities.toTagConfiguration(any(Object.class), any(TagPath.class)))
                .thenReturn(List.of());
            String body = "{\"path\":\"[default]a\",\"json\":\"{}\",\"signature\":\""
                + TagRouteHandler.signature(json) + "\"}";
            assertThat(mutationError(provider, body, TagRouteHandler::save))
                .contains("The save of '[default]a' was sent, but its outcome is unknown");
        }
    }

    @Test
    @DisplayName("a delete that stops part-way names what it had already deleted")
    void timedOutDeleteNamesWhatWasDeleted() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        doReturn(CompletableFuture.completedFuture(List.of(QualityCode.Good)), unanswered())
            .when(provider).removeTagConfigsAsync(anyList(), any(SecurityContext.class));
        assertThat(mutationError(provider, "{\"paths\":[\"[default]a\",\"[default]b\",\"[default]c\"]}",
            TagRouteHandler::delete))
            .contains("The delete of '[default]b' was sent, but its outcome is unknown",
                "already deleted: '[default]a';", "the paths after it were not sent");
    }

    @Test
    @DisplayName("a save that succeeded but whose read back got no answer says it was saved")
    void savedButNotReadBack() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        CompletableFuture<?> read =
            CompletableFuture.completedFuture(List.of(mock(TagConfigurationModel.class)));
        doReturn(read, read, unanswered())
            .when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        doReturn(CompletableFuture.completedFuture(List.of(QualityCode.Good))).when(provider)
            .saveTagConfigsAsync(any(), any(CollisionPolicy.class), any(SecurityContext.class));
        String json = "{\"name\":\"a\",\"tagType\":\"AtomicTag\"}";
        try (MockedStatic<TagUtilities> utilities = mockStatic(TagUtilities.class)) {
            utilities.when(() -> TagUtilities.jsonToString(any())).thenReturn(json);
            utilities.when(() -> TagUtilities.toTagConfiguration(any(Object.class), any(TagPath.class)))
                .thenReturn(List.of());
            GatewayContext context = mock(GatewayContext.class);
            GatewayTagManager manager = mock(GatewayTagManager.class);
            when(context.getTagManager()).thenReturn(manager);
            when(manager.getTagProvider(anyString())).thenReturn(provider);
            RequestContext req = mock(RequestContext.class, RETURNS_DEEP_STUBS);
            when(req.getRequest()).thenReturn(mock(HttpServletRequest.class));
            when(req.readBody()).thenReturn("{\"path\":\"[default]a\",\"json\":\"{}\",\"signature\":\""
                + TagRouteHandler.signature(json) + "\"}");

            JsonObject answer = (JsonObject) new TagRouteHandler(context, () -> null)
                .save(req, mock(HttpServletResponse.class));

            assertThat(answer.get("ok").getAsBoolean()).isTrue();
            assertThat(answer.get("warning").getAsString()).contains("Reading it back afterwards timed out");
            assertThat(answer.has("signature")).isFalse();
        }
    }

    @ParameterizedTest(name = "{0} stored as {1}")
    @CsvSource(delimiter = '|', quoteCharacter = '`', value = {
        "{\"value\":3000000000} | {\"value\":null} | 3000000000 was not kept: the gateway stored no value for 'v'",
        "{\"value\":\"abc\"} | {\"value\":null} | \"abc\" was not kept: the gateway stored no value for 'v'",
        "{\"value\":4.7,\"dataType\":{}} | {\"value\":5} | 4.7 was not kept: the gateway stored 5 for 'v'",
        "{\"value\":\"1e3\",\"dataType\":{}} | {\"value\":1} | \"1e3\" was not kept: the gateway stored 1 for 'v'",
        // A Float4's own rounding, a type that is no number, no value sent, and a value the stored one inherits.
        "{\"value\":4.7,\"dataType\":{}} | {\"value\":4.699999809265137} | ``",
        "{\"value\":3000000000,\"dataType\":{}} | {\"value\":\"3000000000\"} | ``",
        "{\"value\":null} | {\"value\":null} | ``",
        "{\"value\":5} | {} | ``",
        "{\"parameters\":{\"n\":{\"value\":4.7}}} | {\"parameters\":{\"N\":{\"value\":4}}} "
            + "| 4.7 was not kept: the gateway stored 4 for parameter \"n\" of 'v'",
        "{\"parameters\":{\"k\":{\"value\":\"Int8\"}}} | {\"parameters\":{\"k\":{\"value\":null}}} "
            + "| \"Int8\" was not kept: the gateway stored no value for parameter \"k\" of 'v'",
        // An instance's parameter that the definition does not have; a definition's own are not judged by another.
        "{\"parameters\":{\"n\":{\"value\":4},\"gone\":{\"value\":1}}} "
            + "| {\"tagType\":\"UdtInstance\",\"typeId\":\"T\",\"parameters\":{\"N\":{\"value\":4}}} "
            + "| parameter \"gone\" of 'v' was not kept: its UDT definition has no such parameter",
        "{\"parameters\":{\"n\":{\"value\":4},\"gone\":{\"value\":1}}} | {\"parameters\":{\"n\":{\"value\":4}}} | ``",
        // Beyond 2^53 to the last digit, in a list and as text too; a Float4 keeps fewer.
        "{\"value\":9007199254740993} | {\"value\":9007199254740992} "
            + "| 9007199254740993 was not kept: the gateway stored 9007199254740992 for 'v'",
        "{\"value\":\"-9007199254740993\"} | {\"value\":-9007199254740992} "
            + "| \"-9007199254740993\" was not kept: the gateway stored -9007199254740992 for 'v'",
        "{\"value\":[1,9007199254740993]} | {\"value\":[1,9007199254740992]} "
            + "| [1,9007199254740993] was not kept: the gateway stored [1,9007199254740992] for 'v'",
        "{\"value\":9007199254740993} | {\"value\":9007199254740993} | ``",
        "{\"value\":9007199254740993} | {\"value\":9.0071993E15} | ``",
        "{\"value\":\"3000000000 \"} | {\"value\":3000000000} | ``",
        // A number every type holds is stored as it is: another one there is somebody else's save.
        "{\"value\":2} | {\"value\":3} | ``",
        // An explicit null, and one in a list, which a list of whole numbers has as 0.
        "{\"value\":null} | {\"value\":5} | null was not kept: the gateway stored 5 for 'v'",
        "{\"value\":[1,null]} | {\"value\":[1,0]} | [1,null] was not kept: the gateway stored [1,0] for 'v', without the null",
        "{\"parameters\":{\"k\":{\"value\":null}}} | {\"parameters\":{\"k\":{\"value\":\"x\"}}} "
            + "| null was not kept: the gateway stored \"x\" for parameter \"k\" of 'v'"})
    @DisplayName("what the gateway did not keep of a value is said")
    void valuesNotKept(String sent, String stored, String said) {
        List<String> found = TagRouteHandler.valuesNotKept(
            TagRouteHandler.parseObject(sent), TagRouteHandler.parseObject(stored), "v");

        assertThat(found).isEqualTo(said.isEmpty() ? List.of() : List.of(said));
    }

    /** Save `sent` over tag [default]a while the gateway then reads back `after`; the whole answer. */
    private static JsonObject saveThenRead(String sent, String after) throws Exception {
        // Of the same data type: a tag that gets another one can have its old value in any form.
        String before = "{\"name\":\"a\",\"tagType\":\"AtomicTag\"," + (sent.contains("Int8") ? "\"dataType\":\"Int8\"," : "") + "\"value\":1}";
        TagConfigurationModel read = mock(TagConfigurationModel.class);
        TagConfigurationModel now = mock(TagConfigurationModel.class);
        when(now.getPath()).thenReturn(TagRouteHandler.parse("[default]a"));
        TagProvider provider = mock(TagProvider.class);
        doReturn(CompletableFuture.completedFuture(List.of(read)), CompletableFuture.completedFuture(List.of(read)),
            CompletableFuture.completedFuture(List.of(now)))
            .when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        doReturn(CompletableFuture.completedFuture(List.of(QualityCode.Good))).when(provider)
            .saveTagConfigsAsync(any(), any(CollisionPolicy.class), any(SecurityContext.class));
        doAnswer(asked -> CompletableFuture.completedFuture(asked.<List<?>>getArgument(0).stream()
            .map(each -> new BasicQualifiedValue(null, QualityCode.Bad_Disabled)).toList())).when(provider)
            .readAsync(anyList(), any(SecurityContext.class));
        var beforeJson = TagUtilities.stringToJson(before).getAsJsonObject();
        var afterJson = TagUtilities.stringToJson(after).getAsJsonObject();
        // Only the two models are stood in for: the platform's own parser decides what is the same tag.
        try (MockedStatic<TagUtilities> utilities = mockStatic(TagUtilities.class, CALLS_REAL_METHODS)) {
            utilities.when(() -> TagUtilities.toJsonObject(read)).thenReturn(beforeJson);
            utilities.when(() -> TagUtilities.toJsonObject(now)).thenReturn(afterJson);
            GatewayContext context = mock(GatewayContext.class);
            GatewayTagManager manager = mock(GatewayTagManager.class);
            when(context.getTagManager()).thenReturn(manager);
            when(manager.getTagProvider(anyString())).thenReturn(provider);
            RequestContext req = mock(RequestContext.class, RETURNS_DEEP_STUBS);
            when(req.getRequest()).thenReturn(mock(HttpServletRequest.class));
            JsonObject body = new JsonObject();
            body.addProperty("path", "[default]a");
            body.addProperty("json", sent);
            body.addProperty("signature", TagRouteHandler.signature(TagUtilities.jsonToString(beforeJson)));
            when(req.readBody()).thenReturn(body.toString());

            JsonObject answer = (JsonObject) new TagRouteHandler(context, () -> null)
                .save(req, mock(HttpServletResponse.class));

            assertThat(answer.get("ok").getAsBoolean()).isTrue();
            assertThat(answer.has("warning")).isFalse();
            if (answer.has("signature")) {
                assertThat(answer.get("signature").getAsString())
                    .isEqualTo(TagRouteHandler.signature(TagUtilities.jsonToString(afterJson)));
            }
            return answer;
        }
    }

    /** What an import of a new tag with the value 1 says when the gateway then has 50, last changed at that time. */
    private static JsonObject importedOverDeleted(long changed) throws Exception {
        TagPath path = TagRouteHandler.parse("[default]a");
        TagConfigurationModel now = mock(TagConfigurationModel.class);
        when(now.getPath()).thenReturn(path);
        TagProvider provider = mock(TagProvider.class);
        doReturn(CompletableFuture.completedFuture(List.of(now))).when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        // Nothing is there at the first read.
        doReturn(CompletableFuture.completedFuture(List.of(new BasicQualifiedValue(null, QualityCode.Bad_NotFound)))).doAnswer(asked ->
            CompletableFuture.completedFuture(asked.<List<?>>getArgument(0).stream().map(String::valueOf)
                .map(each -> new BasicQualifiedValue(each.endsWith("Type") ? "Int4" : each.endsWith("Source") ? "memory" : (Object) 50,
                    QualityCode.Good, new Date(changed))).toList())).when(provider).readAsync(anyList(), any(SecurityContext.class));
        String tag = "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"valueSource\":\"memory\",\"dataType\":\"Int4\",\"value\":%d}";
        var stored = TagUtilities.stringToJson(tag.formatted(50)).getAsJsonObject();
        try (MockedStatic<TagUtilities> utilities = mockStatic(TagUtilities.class, CALLS_REAL_METHODS)) {
            utilities.when(() -> TagUtilities.toJsonObject(now)).thenReturn(stored);
            JsonObject answer = new JsonObject();
            answer.addProperty("ok", true);
            answer.add("results", new JsonArray());
            NewTags.of(provider, TagRouteHandler.parse("[default]"), TagRouteHandler.parseObject(tag.formatted(1)), CollisionPolicy.Overwrite)
                .checkKept(answer, List.of(QualityCode.Good), 1000);
            return answer;
        }
    }

    @Test
    @DisplayName("a new tag with the value of a deleted one is named, and one that somebody wrote after the import is not")
    void aDeletedTagsValueIsNamed() throws Exception {
        JsonObject revived = importedOverDeleted(900);
        assertThat(revived.get("ok").getAsBoolean()).isFalse();
        assertThat(revived.get("results").toString()).contains("1 was not kept: 'a' has 50");
        assertThat(importedOverDeleted(1100).get("ok").getAsBoolean()).isTrue();
    }

    @Test
    @DisplayName("an import of tags that read as they were sent reads one configuration, and a tag that does not has its own compared")
    void onlyWhatCanDifferIsCompared() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        doAnswer(asked -> CompletableFuture.completedFuture(asked.<List<?>>getArgument(0).stream().map(each -> String.valueOf(each).toLowerCase(Locale.ROOT))
            .map(each -> new BasicQualifiedValue(each.endsWith("tagtype") ? "AtomicTag" : each.endsWith("datatype") ? "Int4"
                : each.endsWith("source") ? "memory" : each.endsWith("mode") ? "Off" : (Object) (each.endsWith("/c") ? 4 : 5), QualityCode.Good, new Date(900))).toList()))
            .when(provider).readAsync(anyList(), any(SecurityContext.class));
        List<String> read = new ArrayList<>();
        doAnswer(asked -> {
            asked.<List<?>>getArgument(0).forEach(each -> read.add(String.valueOf(each)));
            return CompletableFuture.completedFuture(List.of());
        }).when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        String tag = "{\"name\":\"%s\",\"tagType\":\"AtomicTag\",\"valueSource\":\"memory\",\"dataType\":\"Int4\",\"value\":5}";
        for (String third : List.of("d", "c")) {
            JsonObject answer = new JsonObject();
            answer.addProperty("ok", true);
            answer.add("results", new JsonArray());
            JsonObject document = TagRouteHandler.parseObject("{\"tags\":[" + tag.formatted("a") + "," + tag.formatted("b") + "," + tag.formatted(third) + "]}");
            NewTags.of(provider, TagRouteHandler.parse("[default]f"), document, CollisionPolicy.Overwrite).checkKept(answer, List.of(QualityCode.Good), 1000);
            // The last one is read before the readings, which then come after what the write has left to do.
            assertThat(read).isEqualTo("d".equals(third) ? List.of("[default]f/d") : List.of("[default]f/d", "[default]f/c", "[default]f/c"));
        }
    }

    @Test
    @DisplayName("a save answers with the signature of what it wrote, however that was typed")
    void saveAnswersWithItsOwnSignature() throws Exception {
        assertThat(saveThenRead("{\"tagType\":\"AtomicTag\",\"value\":2.0,\"tooltip\":\"mine\"}",
            "{\"tooltip\":\"mine\",\"value\":2,\"tagType\":\"AtomicTag\",\"name\":\"a\"}").has("signature")).isTrue();
    }

    @Test
    @DisplayName("a save that somebody else's landed on top of answers with no signature")
    void saveAnswersWithNoSignatureForSomebodyElses() throws Exception {
        assertThat(saveThenRead("{\"tagType\":\"AtomicTag\",\"value\":2}",
            "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"value\":3}").has("signature")).isFalse();
        assertThat(saveThenRead("{\"tagType\":\"AtomicTag\",\"value\":2}",
            "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"value\":2,\"tooltip\":\"theirs\"}").has("signature")).isFalse();
    }

    @Test
    @DisplayName("a null that the platform puts in a tag without a value is not somebody else's save, and a value is")
    void saveAnswersWithItsOwnSignatureForATagWithoutAValue() throws Exception {
        String sent = "{\"tagType\":\"AtomicTag\",\"dataType\":\"String\"}";
        assertThat(saveThenRead(sent, "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"dataType\":\"String\",\"value\":null}").has("signature")).isTrue();
        assertThat(saveThenRead(sent, "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"dataType\":\"String\",\"value\":\"x\"}").has("signature")).isFalse();
    }

    @Test
    @DisplayName("a save is told from somebody else's by the last digit of an Int8, which a double rounds away")
    void saveIsToldFromAnotherByItsLastDigit() throws Exception {
        String sent = "{\"tagType\":\"AtomicTag\",\"dataType\":\"Int8\",\"value\":9007199254740993}";
        assertThat(saveThenRead(sent, "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"dataType\":\"Int8\","
            + "\"value\":9007199254740992}").has("signature")).isFalse();
        assertThat(saveThenRead(sent, "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"dataType\":\"Int8\","
            + "\"value\":9007199254740993}").has("signature")).isTrue();
    }

    @Test
    @DisplayName("a number longer than 64 bits is refused where the tag or the parameter holds whole numbers")
    void tooLongNumbersAreFound() {
        assertThat(range("{\"dataType\":\"Int8\",\"value\":9223372036854775808}")).contains("9223372036854775808 is too long");
        assertThat(range("{\"dataType\":\"Int8\",\"value\":-9223372036854775809}")).contains("is too long");
        assertThat(range("{\"dataType\":\"Int8\",\"value\":1e99999}")).contains("is too long");
        assertThat(range("{\"dataType\":\"Int8\",\"value\":9223372036854775807}")).isNull();
        assertThat(range("{\"dataType\":\"Int8\",\"value\":-9223372036854775808}")).isNull();
        assertThat(range("{\"dataType\":\"Int8Array\",\"value\":[1,18446744073709551617]}")).contains("is too long");
        assertThat(range("{\"dataType\":\"Float8\",\"value\":10000000000000000000}")).isNull();
        assertThat(range("{\"parameters\":{\"p\":{\"dataType\":\"Integer\",\"value\":18446744073709551617}}}"))
            .contains("is too long");
        assertThat(range("{\"parameters\":{\"p\":{\"dataType\":\"Float\",\"value\":10000000000000000000}}}")).isNull();
    }

    @Test
    @DisplayName("a number a smaller whole-number tag would wrap is refused, and the range is that type's")
    void numbersThatWouldWrapAreFound() {
        assertRange("\"dataType\":\"Int1\",", -128, 127);
        assertRange("\"dataType\":\"Int2\",", -32768, 32767);
        assertRange("\"dataType\":\"Int4\",", -2147483648, 2147483647);
        assertRange("", -2147483648, 2147483647);
        assertThat(range("{\"dataType\":\"Int2Array\",\"value\":[1,70000]}")).contains("70000 is too long");
        for (String type : List.of("Integer", "Long")) {
            assertThat(range("{\"parameters\":{\"p\":{\"dataType\":\"" + type + "\",\"value\":3000000000}}}")).isNull();
        }
    }

    @Test
    @DisplayName("a number is not judged where the data type is bound to a UDT parameter, and is where it is null")
    void numbersOfABoundDataTypeAreLeftAlone() {
        String bound = "{\"bindType\":\"parameter\",\"binding\":\"{type}\"}";
        for (String number : List.of("4.7", "3000000000")) {
            assertThat(range("{\"dataType\":" + bound + ",\"value\":" + number + "}")).isNull();
            assertThat(range("{\"dataType\":null,\"value\":" + number + "}")).contains("-2147483648 to 2147483647");
        }
    }

    private static void assertRange(String type, long min, long max) {
        assertThat(range("{" + type + "\"value\":" + min + "}")).isNull();
        assertThat(range("{" + type + "\"value\":" + max + "}")).isNull();
        for (long wraps : new long[] {min - 1, max + 1}) {
            assertThat(range("{" + type + "\"value\":" + wraps + "}"))
                .isEqualTo(wraps + " is too long for a whole number here: the range is " + min + " to " + max);
        }
    }

    @Test
    @DisplayName("a fraction is refused where the tag or the parameter holds whole numbers")
    void fractionsAreFound() {
        for (String type : List.of("Int1", "Int2", "Int4", "Int8")) {
            assertThat(range("{\"dataType\":\"" + type + "\",\"value\":4.7}")).contains("4.7 is not a whole number");
            assertThat(range("{\"dataType\":\"" + type + "\",\"value\":4.0}")).isNull();
        }
        assertThat(range("{\"parameters\":{\"p\":{\"dataType\":\"Long\",\"value\":4.7}}}")).contains("not a whole number");
        assertThat(range("{\"dataType\":\"Float8\",\"value\":4.7}")).isNull();
    }

    private static String range(String config) {
        return TagRouteHandler.rangeProblem(TagRouteHandler.parseObject(config));
    }

    @Test
    @DisplayName("Write Value refuses a number too long for the tag, and sends a Float8 the same one")
    void writeRefusesTooLongNumber() throws Exception {
        GatewayTagManager manager = mock(GatewayTagManager.class);
        HttpServletResponse resp = mock(HttpServletResponse.class);
        assertThat(sendTooLong(manager, "Int8", resp, "{\"path\":\"[default]a\",\"value\":10000000000000000000}",
            TagRouteHandler::write).get("error").getAsString()).contains("10000000000000000000 is too long");
        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        verify(manager, never()).writeAsync(anyList(), anyList(), any(SecurityContext.class));

        doReturn(CompletableFuture.completedFuture(List.of(QualityCode.Good))).when(manager)
            .writeAsync(anyList(), anyList(), any(SecurityContext.class));
        assertThat(sendTooLong(manager, "Float8", resp, "{\"path\":\"[default]a\",\"value\":10000000000000000000}",
            TagRouteHandler::write).get("ok").getAsBoolean()).isTrue();
        verify(manager).writeAsync(anyList(),
            argThat(values -> ((QualifiedValue) values.get(0)).getValue().equals(1e19)), any(SecurityContext.class));
    }

    @Test
    @DisplayName("Write Value and a tag save refuse 3000000000 and 4.7 for an Int4, and a property of it takes them")
    void int4RefusesWhatItWouldChange() throws Exception {
        for (String number : List.of("3000000000", "4.7")) {
            GatewayTagManager manager = mock(GatewayTagManager.class);
            HttpServletResponse resp = mock(HttpServletResponse.class);
            assertThat(sendTooLong(manager, "Int4", resp, "{\"path\":\"[default]a\",\"value\":" + number + "}",
                TagRouteHandler::write).get("error").getAsString()).contains("-2147483648 to 2147483647");
            verify(manager, never()).writeAsync(anyList(), anyList(), any(SecurityContext.class));

            JsonObject body = new JsonObject();
            body.addProperty("path", "[default]a");
            body.addProperty("json", "{\"tagType\":\"AtomicTag\",\"value\":" + number + ",\"dataType\":\"Int4\"}");
            body.addProperty("signature", TagRouteHandler.signature(
                TagUtilities.jsonToString(TagUtilities.stringToJson(tagOf("Int4")))));
            assertThat(sendTooLong(manager, "Int4", resp, body.toString(), TagRouteHandler::save)
                .get("error").getAsString()).contains("-2147483648 to 2147483647");
            verify(resp, times(2)).setStatus(HttpServletResponse.SC_BAD_REQUEST);

            doReturn(CompletableFuture.completedFuture(List.of(QualityCode.Good))).when(manager)
                .writeAsync(anyList(), anyList(), any(SecurityContext.class));
            assertThat(sendTooLong(manager, "Int4", resp, "{\"path\":\"[default]a.EngHigh\",\"value\":" + number + "}",
                TagRouteHandler::write).get("ok").getAsBoolean()).isTrue();
        }
    }

    @Test
    @DisplayName("a tag save with a number too long for its data type is refused before anything is written")
    void saveRefusesTooLongNumber() throws Exception {
        HttpServletResponse resp = mock(HttpServletResponse.class);
        JsonObject body = new JsonObject();
        body.addProperty("path", "[default]a");
        body.addProperty("json", "{\"tagType\":\"AtomicTag\",\"dataType\":\"Int8\",\"value\":18446744073709551617}");
        body.addProperty("signature", TagRouteHandler.signature(
            TagUtilities.jsonToString(TagUtilities.stringToJson(tagOf("Int8")))));
        assertThat(sendTooLong(mock(GatewayTagManager.class), "Int8", resp, body.toString(), TagRouteHandler::save)
            .get("error").getAsString()).contains("18446744073709551617 is too long");
        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
    }

    private static final String OVER_INT = "3000000000 is too long for a whole number here: "
        + "the range is -2147483648 to 2147483647";

    @Test
    @DisplayName("a tag save, from the JSON tab or REST, refuses a property's number its type cannot hold, naming both")
    void saveRefusesPropertyOutOfRange() throws Exception {
        String longs = " is too long for a whole number here: the range is -9223372036854775808 to 9223372036854775807";
        assertThat(savingProperty("\"historyMaxAge\":3000000000")).isEqualTo("historyMaxAge: " + OVER_INT);
        // The platform reads a property's name whatever its case.
        assertThat(savingProperty("\"HistoryMaxAge\":3000000000")).isEqualTo("historyMaxAge: " + OVER_INT);
        assertThat(savingProperty("\"historySampleRate\":4.7")).isEqualTo("historySampleRate: 4.7 is not a whole number, "
            + "and only those are kept here: the range is -2147483648 to 2147483647");
        assertThat(savingProperty("\"executionRate\":9223372036854775808"))
            .isEqualTo("executionRate: 9223372036854775808" + longs);
        assertThat(savingProperty("\"alarms\":[{\"name\":\"Low\"},{\"name\":\"Hi\",\"bitPosition\":3000000000}]"))
            .isEqualTo("alarm \"Hi\", bitPosition: " + OVER_INT);
    }

    /** What a save of this property over tag [default]a is refused with. */
    private static String savingProperty(String property) throws Exception {
        HttpServletResponse resp = mock(HttpServletResponse.class);
        JsonObject body = new JsonObject();
        body.addProperty("path", "[default]a");
        body.addProperty("json", "{\"tagType\":\"AtomicTag\",\"dataType\":\"Float8\"," + property + "}");
        body.addProperty("signature", TagRouteHandler.signature(
            TagUtilities.jsonToString(TagUtilities.stringToJson(tagOf("Float8")))));
        JsonObject answer = sendTooLong(mock(GatewayTagManager.class), "Float8", resp, body.toString(),
            TagRouteHandler::save);
        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        return answer.get("error").getAsString();
    }

    @Test
    @DisplayName("a write to a tag's or an alarm's property refuses a number its type cannot hold, and a parameter takes it")
    void writeRefusesPropertyOutOfRange() throws Exception {
        for (String property : List.of("a.historyMaxAge", "a/Alarms/Hi.bitPosition", "Alarms/P.historyMaxAge")) {
            GatewayTagManager manager = mock(GatewayTagManager.class);
            HttpServletResponse resp = mock(HttpServletResponse.class);
            assertThat(sendTooLong(manager, "Float8", resp,
                "{\"path\":\"[default]" + property + "\",\"value\":3000000000}", TagRouteHandler::write)
                .get("error").getAsString()).isEqualTo(property.substring(property.indexOf('.') + 1) + ": " + OVER_INT);
            verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
            verify(manager, never()).writeAsync(anyList(), anyList(), any(SecurityContext.class));
        }
        GatewayTagManager manager = mock(GatewayTagManager.class);
        doReturn(CompletableFuture.completedFuture(List.of(QualityCode.Good))).when(manager)
            .writeAsync(anyList(), anyList(), any(SecurityContext.class));
        // A parameter that happens to have a property's name.
        assertThat(sendTooLong(manager, "Float8", mock(HttpServletResponse.class),
            "{\"path\":\"[default]a/Parameters.historyMaxAge\",\"value\":3000000000}", TagRouteHandler::write)
            .get("ok").getAsBoolean()).isTrue();
    }

    private static final String NESTED = "{\"name\":\"f\",\"tagType\":\"Folder\",\"tags\":["
        + "{\"name\":\"ok\",\"tagType\":\"AtomicTag\"},"
        + "{\"name\":\"b\",\"tagType\":\"AtomicTag\",\"historyMaxAge\":3000000000}]}";

    @Test
    @DisplayName("a create refuses a property's number its type cannot hold, in a tag inside a folder too")
    void createRefusesPropertyOutOfRange() throws Exception {
        assertThat(making("json", NESTED, TagRouteHandler::create)).isEqualTo("tag \"b\", historyMaxAge: " + OVER_INT);
    }

    @Test
    @DisplayName("a JSON import refuses a property's number its type cannot hold, in a tag inside a folder too")
    void importRefusesPropertyOutOfRange() throws Exception {
        assertThat(making("content", NESTED, TagRouteHandler::importTags))
            .isEqualTo("tag \"b\", historyMaxAge: " + OVER_INT);
    }

    /** What the route refuses this document of new tags with. */
    private static String making(String key, String document, Route route) throws Exception {
        HttpServletResponse resp = mock(HttpServletResponse.class);
        JsonObject body = new JsonObject();
        body.addProperty("basePath", "[default]");
        body.addProperty(key, document);
        JsonObject answer = sendTooLong(mock(GatewayTagManager.class), "Float8", resp, body.toString(), route);
        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        return answer.get("error").getAsString();
    }

    @Test
    @DisplayName("new tags are judged by what they name: a value with no data type may be a Float8 member's override")
    void newTagsAreJudgedByWhatTheyName() {
        String tag = "{\"name\":\"a\",\"tagType\":\"AtomicTag\",";
        for (String fits : List.of("\"historyMaxAge\":2147483647", "\"executionRate\":3000000000", "\"engHigh\":3000000000.5",
            "\"custom\":3000000000", "\"historyMaxAge\":{\"bindType\":\"parameter\",\"binding\":\"{x}\"}", "\"value\":7.5",
            "\"dataType\":\"Float8\",\"value\":7.5", "\"parameters\":{\"p\":{\"value\":7.5}}")) {
            assertThat(TagRouteHandler.newTagsRangeProblem(tag + fits + "}")).isNull();
        }
        assertThat(TagRouteHandler.newTagsRangeProblem(tag + "\"dataType\":\"Int4\",\"value\":3000000000}"))
            .isEqualTo(OVER_INT);
    }

    @Test
    @DisplayName("a new tag's value, alarms and children are judged whatever the case of their keys")
    void newTagsAreJudgedWhateverTheCaseOfTheirKeys() {
        String tag = "{\"Name\":\"a\",\"tagType\":\"AtomicTag\",";
        assertThat(TagRouteHandler.newTagsRangeProblem(tag + "\"DataType\":\"Int4\",\"Value\":3000000000}"))
            .isEqualTo(OVER_INT);
        assertThat(TagRouteHandler.newTagsRangeProblem(tag + "\"Alarms\":[{\"Name\":\"Hi\",\"bitPosition\":3000000000}]}"))
            .isEqualTo("alarm \"Hi\", bitPosition: " + OVER_INT);
        assertThat(TagRouteHandler.newTagsRangeProblem("{\"Tags\":[" + tag + "\"historyMaxAge\":3000000000}]}"))
            .isEqualTo("tag \"a\", historyMaxAge: " + OVER_INT);
        // Of two keys that differ only in case the platform keeps the last.
        assertThat(TagRouteHandler.newTagsRangeProblem(
            tag + "\"dataType\":\"Int4\",\"Value\":3000000000,\"value\":5}")).isNull();
    }

    @Test
    @DisplayName("a tag save judges the value, the alarms and the name whatever the case of their keys")
    void saveJudgesWhateverTheCaseOfTheKeys() throws Exception {
        assertThat(savingProperty("\"DataType\":\"Int4\",\"Value\":3000000000")).isEqualTo(OVER_INT);
        assertThat(savingProperty("\"Alarms\":[{\"name\":\"Hi\",\"bitPosition\":3000000000}]"))
            .isEqualTo("alarm \"Hi\", bitPosition: " + OVER_INT);
        assertThat(savingProperty("\"Name\":\"b\"")).contains("use rename");
    }

    @Test
    @DisplayName("a number sent as text is judged as the number, and where the type is bound, or the value is, it is left alone")
    void numbersSentAsTextAreJudged() throws Exception {
        String over = "\"3000000000\"" + OVER_INT.substring("3000000000".length());
        String fraction = "\"4.7\" is not a whole number, and only those are kept here: the range is ";
        assertThat(range("{\"dataType\":\"Int4\",\"value\":\"3000000000\"}")).isEqualTo(over);
        assertThat(range("{\"dataType\":\"Int4\",\"value\":\"4.7\"}")).startsWith(fraction);
        assertThat(range("{\"parameters\":{\"p\":{\"dataType\":\"Integer\",\"value\":\"4.7\"}}}"))
            .startsWith("parameter \"p\": " + fraction);
        assertThat(savingProperty("\"historyMaxAge\":\"3000000000\"")).isEqualTo("historyMaxAge: " + over);
        assertThat(savingProperty("\"historyMaxAge\":\"4.7\"")).startsWith("historyMaxAge: " + fraction);
        String binding = "{\"bindType\":\"parameter\",\"binding\":\"4.7\"}";
        for (String kept : List.of("\"Int4\",\"value\":\"7\"", "\"Int4\",\"value\":true",
            "\"String\",\"value\":\"4.7\"", "\"Float8\",\"value\":\"4.7\"", binding + ",\"value\":\"4.7\"",
            "\"Int4\",\"value\":" + binding, "\"Int4\",\"historyMaxAge\":\"7\"", "\"Int4\",\"historyMaxAge\":" + binding)) {
            String config = "{\"dataType\":" + kept + "}";
            assertThat(range(config)).isNull();
            assertThat(TagRouteHandler.newTagsRangeProblem(config)).isNull();
        }
    }

    /**
     * What the platform's parser keeps of text for a whole number, run on the 8.3.0 and 8.3.11 jars: the same for an
     * Int4 and an Int8 value, an Integer and a Long property, an alarm's bitPosition and an Integer parameter.
     *
     * <pre>
     * "1e3"   1        refused
     * "0x10"  0        refused
     * ""      0        refused
     * " "     0        refused
     * " 7 "   nothing  refused (8.3.0 throws for a property, 8.3.11 drops it)
     * "true"  1        refused
     * "+7"    7        taken
     * "07"    7        taken
     * "7.0"   7        taken
     * "7 "    7        taken
     * </pre>
     */
    @Test
    @DisplayName("text the platform would keep as another number, or drop, is refused as not whole, and the rest is taken")
    void textThePlatformMisreadsIsRefused() throws Exception {
        for (String misread : List.of("1e3", "0x10", "", " ", " 7 ", "true", "seven")) {
            String said = "\"" + misread + "\" is not a whole number, and only those are kept here: the range is ";
            String text = "\"" + misread + "\"";
            for (String type : List.of("Int1", "Int2", "Int4", "Int8")) {
                assertThat(range("{\"dataType\":\"" + type + "\",\"value\":" + text + "}")).startsWith(said);
            }
            assertThat(range("{\"dataType\":\"Int4Array\",\"value\":[\"7\"," + text + "]}")).startsWith(said);
            assertThat(range("{\"parameters\":{\"p\":{\"dataType\":\"Integer\",\"value\":" + text + "}}}"))
                .startsWith("parameter \"p\": " + said);
            assertThat(savingProperty("\"historyMaxAge\":" + text)).startsWith("historyMaxAge: " + said);
            assertThat(savingProperty("\"alarms\":[{\"name\":\"Hi\",\"bitPosition\":" + text + "}]"))
                .startsWith("alarm \"Hi\", bitPosition: " + said);
            assertThat(range("{\"dataType\":\"String\",\"value\":" + text + "}")).isNull();
            String forFloat = range("{\"dataType\":\"Float8\",\"value\":" + text + "}");
            assertThat(forFloat).isEqualTo(List.of("1e3", " 7 ").contains(misread) ? null
                : text + " is not a number, and only those are kept here");
        }
        for (String kept : List.of("7", "-7", "+7", "07", "7.0", "7 ")) {
            assertThat(range("{\"dataType\":\"Int4\",\"historyMaxAge\":\"" + kept + "\",\"value\":\"" + kept + "\"}"))
                .isNull();
        }
        // The platform stores no value for the text of a list.
        assertThat(range("{\"dataType\":\"Int4Array\",\"value\":\"[1,2]\"}")).contains("is text, and only a list is kept here");
    }

    @Test
    @DisplayName("a parameter's type is the one the platform takes its name for, whatever the case")
    void parameterTypesAreReadAsThePlatformDoes() {
        // It has Integer, Float, String, DateTime and DataSet, and takes any other name for Integer.
        for (String whole : List.of("Integer", "integer", "INTEGER", "int4", "Int4", "long", "Double")) {
            assertThat(parameterRange(whole, "4.7")).startsWith("parameter \"p\": 4.7 is not a whole number");
            assertThat(parameterRange(whole, "9223372036854775808")).contains("is too long for a whole number here");
            assertThat(parameterRange(whole, "3000000000")).isNull();
        }
        for (String other : List.of("Float", "float", "FLOAT", "string")) {
            assertThat(parameterRange(other, "4.7")).isNull();
        }
    }

    @Test
    @DisplayName("a refused parameter is named, whichever of them it is")
    void refusedParameterIsNamed() throws Exception {
        String parameters = "\"parameters\":{\"good\":{\"dataType\":\"Integer\",\"value\":1},"
            + "\"bad\":{\"dataType\":\"Integer\",\"value\":4.7}}";
        String said = "parameter \"bad\": 4.7 is not a whole number";
        assertThat(savingProperty(parameters)).startsWith(said);
        assertThat(TagRouteHandler.newTagsRangeProblem("{" + parameters + "}")).startsWith(said);
    }

    @Test
    @DisplayName("a text write to a tag whose configuration cannot be read goes on to the platform")
    void writeGoesOnWhereTheConfigurationCannotBeRead() throws Exception {
        GatewayTagManager manager = managerWithoutConfigurations();

        assertThat(written(manager, "\"hello\"")).contains("\"ok\":true");

        verify(manager).writeAsync(anyList(),
            argThat(values -> ((QualifiedValue) values.get(0)).getValue().equals("hello")), any(SecurityContext.class));
    }

    @Test
    @DisplayName("a number, or text read as one, is not written to a tag whose configuration cannot be read")
    void numberIsNotWrittenWhereTheConfigurationCannotBeRead() throws Exception {
        for (String value : List.of("3000000000", "4.7", "\"3000000000\"", "\"4.7\"", "\"+3000000000\"",
            "\"3000000000 L\"", "\"1e3\"", "\"true\"", "\"\"", "[\"hello\",3000000000]")) {
            GatewayTagManager manager = managerWithoutConfigurations();

            assertThat(written(manager, value)).as(value).contains("Could not write '[default]a': no configuration");

            verify(manager, never()).writeAsync(anyList(), anyList(), any(SecurityContext.class));
        }
    }

    private static GatewayTagManager managerWithoutConfigurations() {
        TagProvider provider = mock(TagProvider.class);
        doReturn(CompletableFuture.failedFuture(new IllegalStateException("no configuration")))
            .when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        GatewayTagManager manager = mock(GatewayTagManager.class);
        when(manager.getTagProvider(anyString())).thenReturn(provider);
        doReturn(CompletableFuture.completedFuture(List.of(QualityCode.Good))).when(manager)
            .writeAsync(anyList(), anyList(), any(SecurityContext.class));
        return manager;
    }

    private static String written(GatewayTagManager manager, String value) throws Exception {
        GatewayContext context = mock(GatewayContext.class);
        when(context.getTagManager()).thenReturn(manager);
        RequestContext req = mock(RequestContext.class, RETURNS_DEEP_STUBS);
        when(req.getRequest()).thenReturn(mock(HttpServletRequest.class));
        when(req.readBody()).thenReturn("{\"path\":\"[default]a\",\"value\":" + value + "}");
        Object answer = new TagRouteHandler(context, () -> null).write(req, mock(HttpServletResponse.class));
        verify(manager).getTagProvider("default");
        return answer.toString();
    }

    private static String parameterRange(String type, String value) {
        String config = "{\"parameters\":{\"p\":{\"dataType\":\"" + type + "\",\"value\":" + value + "}}}";
        String problem = range(config);
        assertThat(TagRouteHandler.newTagsRangeProblem(config)).isEqualTo(problem);
        return problem;
    }

    @Test
    @DisplayName("Write Value refuses a fraction sent as text for an Int4")
    void writeRefusesFractionSentAsText() throws Exception {
        GatewayTagManager manager = mock(GatewayTagManager.class);
        assertThat(sendTooLong(manager, "Int4", mock(HttpServletResponse.class),
            "{\"path\":\"[default]a\",\"value\":\"4.7\"}", TagRouteHandler::write).get("error").getAsString())
            .startsWith("\"4.7\" is not a whole number");
        verify(manager, never()).writeAsync(anyList(), anyList(), any(SecurityContext.class));
    }

    private static String tagOf(String dataType) {
        return "{\"name\":\"a\",\"tagType\":\"AtomicTag\",\"dataType\":\"" + dataType + "\"}";
    }

    /** What the route answers `requestBody` for a tag [default]a of this data type. */
    private static JsonObject sendTooLong(GatewayTagManager manager, String dataType, HttpServletResponse resp,
                                          String requestBody, Route route) throws Exception {
        TagConfigurationModel tag = mock(TagConfigurationModel.class);
        TagProvider provider = mock(TagProvider.class);
        doReturn(CompletableFuture.completedFuture(List.of(tag)))
            .when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        when(manager.getTagProvider(anyString())).thenReturn(provider);
        GatewayContext context = mock(GatewayContext.class);
        when(context.getTagManager()).thenReturn(manager);
        RequestContext req = mock(RequestContext.class, RETURNS_DEEP_STUBS);
        when(req.getRequest()).thenReturn(mock(HttpServletRequest.class));
        when(req.readBody()).thenReturn(requestBody);
        var config = TagUtilities.stringToJson(tagOf(dataType)).getAsJsonObject();
        try (MockedStatic<TagUtilities> utilities = mockStatic(TagUtilities.class, CALLS_REAL_METHODS)) {
            utilities.when(() -> TagUtilities.toJsonObject(tag)).thenReturn(config);
            return (JsonObject) route.call(new TagRouteHandler(context, () -> null), req, resp);
        }
    }

    @Test
    @DisplayName("a rename that gets no answer in time is reported as outcome unknown")
    void timedOutRenameIsOutcomeUnknown() throws Exception {
        assertThat(mutationError(mock(TagProvider.class), "{\"path\":\"[default]a\",\"newName\":\"b\"}",
            TagRouteHandler::rename))
            .contains("The rename of '[default]a' was sent, but its outcome is unknown", "no answer in 30 s");
    }

    @Test
    @DisplayName("a move that gets no answer in time is reported as outcome unknown")
    void timedOutMoveIsOutcomeUnknown() throws Exception {
        assertThat(mutationError(mock(TagProvider.class),
            "{\"paths\":[\"[default]a\"],\"destination\":\"[default]f\"}", TagRouteHandler::move))
            .contains("The move to '[default]f' was sent, but its outcome is unknown", "no answer in 30 s");
    }

    @Test
    @DisplayName("an import that gets no answer in time is reported as outcome unknown")
    void timedOutImportIsOutcomeUnknown() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        doReturn(unanswered()).when(provider).importTagsAsync(any(TagPath.class), anyString(), anyString(),
            any(CollisionPolicy.class), any(SecurityContext.class));
        assertThat(mutationError(provider,
            "{\"basePath\":\"[default]f\",\"content\":\"{}\",\"collision\":\"Overwrite\"}", TagRouteHandler::importTags))
            .contains("The import under '[default]f' was sent, but its outcome is unknown", "no answer in 30 s");
    }

    private static CompletableFuture<?> unanswered() throws Exception {
        CompletableFuture<?> future = mock(CompletableFuture.class);
        when(future.get(anyLong(), any(TimeUnit.class))).thenThrow(new TimeoutException());
        return future;
    }

    private interface Route {
        Object call(TagRouteHandler handler, RequestContext req, HttpServletResponse resp) throws Exception;
    }

    /** Call one mutation route against `provider`, with renames and moves unanswered; the 502's message. */
    private static String mutationError(TagProvider provider, String requestBody, Route route) throws Exception {
        GatewayContext context = mock(GatewayContext.class);
        GatewayTagManager manager = mock(GatewayTagManager.class);
        when(context.getTagManager()).thenReturn(manager);
        when(manager.getTagProvider(anyString())).thenReturn(provider);
        doReturn(unanswered()).when(manager)
            .renameTag(any(TagPath.class), anyString(), any(CollisionPolicy.class), any(SecurityContext.class));
        doReturn(unanswered()).when(manager).moveTagsAsync(anyList(), any(TagPath.class), anyBoolean(),
            any(CollisionPolicy.class), any(SecurityContext.class));
        RequestContext req = mock(RequestContext.class, RETURNS_DEEP_STUBS);
        when(req.getRequest()).thenReturn(mock(HttpServletRequest.class));
        when(req.readBody()).thenReturn(requestBody);
        HttpServletResponse resp = mock(HttpServletResponse.class);

        Object body = route.call(new TagRouteHandler(context, () -> null), req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_GATEWAY);
        return unknownOutcome(body);
    }

    /** The message of an answer that also carries the field the page decides on. */
    private static String unknownOutcome(Object body) {
        JsonObject json = (JsonObject) body;
        assertThat(json.has("outcomeUnknown") && json.get("outcomeUnknown").getAsBoolean()).isTrue();
        return json.get("error").getAsString();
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
        return unknownOutcome(body);
    }
}

package com.gaskony.scriptide.gateway.routes;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.CALLS_REAL_METHODS;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.when;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.model.values.BasicQualifiedValue;
import com.inductiveautomation.ignition.common.model.values.QualityCode;
import com.inductiveautomation.ignition.common.tags.TagUtilities;
import com.inductiveautomation.ignition.common.tags.config.TagConfigurationModel;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.MockedStatic;

import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CompletableFuture;

class OwnValuesTest {

    private static JsonObject tag(String json) {
        return JsonParser.parseString(json.replace('\'', '"')).getAsJsonObject();
    }

    @Test
    @DisplayName("Only values inside an instance or a definition are own values, by their full path")
    void in() {
        JsonObject folder = tag("{'name':'F','tagType':'Folder','tags':[{'name':'a','tagType':'AtomicTag','value':1},"
            + "{'name':'i','tagType':'UdtInstance','typeId':'T','tags':[{'name':'m','tagType':'AtomicTag','value':2},{'name':'n','tagType':'AtomicTag'},"
            + "{'name':'sub','tagType':'Folder','tags':[{'name':'o','tagType':'AtomicTag','value':null}]}]}]}");
        assertThat(OwnValues.in(folder, "[default]F").keySet()).containsExactly("[default]F/i/m", "[default]F/i/sub/o");
    }

    @Test
    @DisplayName("Retyped are members with another data type, or one bound to a parameter when a parameter changed")
    void retyped() {
        String bound = "{'name':'B','tagType':'AtomicTag','dataType':{'bindType':'parameter','binding':'{k}'}}";
        JsonObject was = tag("{'name':'T','tagType':'UdtType','parameters':{'k':{'value':'Int4'}},'tags':[{'name':'M','tagType':'AtomicTag','dataType':'Int4'}," + bound + "]}");
        JsonObject typed = tag("{'name':'T','tagType':'UdtType','parameters':{'k':{'value':'Int4'}},'tags':[{'name':'M','tagType':'AtomicTag','dataType':'Int2'}," + bound + "]}");
        JsonObject given = tag("{'name':'T','tagType':'UdtType','parameters':{'k':{'value':'Int2'}},'tags':[{'name':'M','tagType':'AtomicTag','dataType':'Int4'}," + bound + "]}");
        assertThat(OwnValues.retyped(was, was)).isEmpty();
        assertThat(OwnValues.retyped(was, typed)).containsExactly("m");
        assertThat(OwnValues.retyped(was, given)).containsExactly("b");
    }

    @Test
    @DisplayName("All of them can be, when the definition builds on another one or an instance has other parameters")
    void allRetyped() {
        assertThat(OwnValues.retyped(tag("{'name':'T','tagType':'UdtType','typeId':'A'}"), tag("{'name':'T','tagType':'UdtType','typeId':'B'}"))).isNull();
        assertThat(OwnValues.retyped(tag("{'name':'i','tagType':'UdtInstance','typeId':'A'}"),
            tag("{'name':'i','tagType':'UdtInstance','typeId':'A','parameters':{'k':{'value':'Int2'}}}"))).isNull();
    }

    @Test
    @DisplayName("A merge of a data type names that member alone; another parameter or definition can change any")
    void addRetyped() {
        JsonObject was = tag("{'name':'T','tagType':'UdtType','parameters':{'k':{'value':'Int4'}},'tags':[{'name':'M','dataType':'Int4'},{'name':'N','dataType':'Int4'}]}");
        Set<String> names = new TreeSet<>();
        assertThat(OwnValues.addRetyped(was, tag("{'name':'T','tags':[{'name':'m','dataType':'Int2'},{'name':'N','value':1}]}"), true, names)).isTrue();
        assertThat(names).containsExactly("m");
        assertThat(OwnValues.addRetyped(was, tag("{'name':'T','parameters':{'k':{'value':'Int2'}}}"), true, names)).isFalse();
        assertThat(OwnValues.addRetyped(was, tag("{'name':'T','parameters':{'k':{'value':'Int4'}},'tags':[{'name':'N'}]}"), false, names)).isTrue();
        assertThat(names).containsExactly("m", "n");
    }

    @Test
    @DisplayName("What a save left in a member itself is its own: a Float4's number in full, and a table however it is spelled")
    void leaveOutOurs() {
        JsonObject typed = tag("{'name':'m'}");
        JsonObject full = tag("{'name':'m','value':0.10000000149011612}");
        Inherited.leaveOutOurs(typed, full, new JsonPrimitive(0.1));
        assertThat(full).isEqualTo(typed);
        JsonObject theirs = tag("{'name':'m','value':6}");
        Inherited.leaveOutOurs(typed, theirs, new JsonPrimitive(0.1));
        assertThat(theirs.has("value")).isTrue();
        assertThat(OwnValues.isSame(new JsonPrimitive(16777217), new JsonPrimitive(16777216))).isFalse();

        JsonObject stored = new JsonObject();
        for (String text : List.of("{\"columns\": [],  \"rows\": []}", "")) {
            stored.addProperty("value", "{\"columns\":[],\"rows\":[]}");
            JsonObject written = new JsonObject();
            written.addProperty("value", text);
            Inherited.leaveOutOurs(written, stored, null);
            assertThat(stored).isEqualTo(written);
        }
        stored.addProperty("value", "{\"columns\":[],\"rows\":[[1]]}");
        Inherited.leaveOutOurs(tag("{'value':''}"), stored, null);
        assertThat(stored.get("value").getAsString()).contains("[1]");
    }

    @Test
    @DisplayName("A definition's value is refused only for another data type than the member has, and only when it does not fit that")
    void inheritedProblem() {
        JsonPrimitive value = new JsonPrimitive(70000);
        assertThat(Inherited.problem(value, tag("{}"), tag("{'dataType':'Int2'}"))).startsWith("The value that it has from its UDT definition").contains("70000");
        assertThat(Inherited.problem(value, tag("{}"), tag("{'dataType':'Int8'}"))).isNull();
        assertThat(Inherited.problem(value, tag("{'dataType':'Int2'}"), tag("{'dataType':'Int2'}"))).isNull();
        assertThat(Inherited.problem(null, tag("{}"), tag("{'dataType':'Int2'}"))).isNull();
    }

    @Test
    @DisplayName("Only what the new type cannot hold can have been lost to it")
    void holds() {
        for (String held : List.of("Int8 107", "Int2 5", "Float4 0.1", "Float4 16777216", "Boolean 1", "String 5", "Int4Array 5", "Int4 \"12\"", "Boolean \"yes\"", "DateTime 0")) {
            assertThat(OwnValues.holds(held.split(" ")[0], JsonParser.parseString(held.split(" ")[1]))).as(held).isTrue();
        }
        for (String lost : List.of("Int2 70000", "Int4 1.5", "Float4 16777217", "Float8 9007199254740993", "Boolean 5", "Int4 \"abc\"", "Int4 [1,2]")) {
            assertThat(OwnValues.holds(lost.split(" ")[0], JsonParser.parseString(lost.split(" ")[1]))).as(lost).isFalse();
        }
    }

    @Test
    @DisplayName("A document that gives a definition the types it has cannot change one")
    void canRetype() {
        JsonObject was = tag("{'name':'T','tagType':'UdtType','parameters':{'p':{'value':1}},'tags':[{'name':'M','tagType':'AtomicTag','dataType':'Int4'}]}");
        JsonObject typed = tag("{'name':'T','tagType':'UdtType','tags':[{'name':'m','tagType':'AtomicTag','dataType':'Int2'}]}");
        JsonObject untyped = tag("{'name':'T','tagType':'UdtType','tags':[{'name':'m','tagType':'AtomicTag','value':5}]}");
        assertThat(OwnValues.canRetype(was, was, false)).isFalse();
        assertThat(OwnValues.canRetype(was, typed, true)).isTrue();
        assertThat(OwnValues.canRetype(was, untyped, true)).isFalse();
        assertThat(OwnValues.canRetype(was, untyped, false)).isTrue();
    }

    @Test
    @DisplayName("A lost value is named, and not one that somebody has written since")
    void changed() throws Exception {
        TagProvider provider = mock(TagProvider.class);
        doAnswer(asked -> CompletableFuture.completedFuture(asked.<List<?>>getArgument(0).stream().map(each -> String.valueOf(each).toLowerCase(Locale.ROOT))
            .map(each -> new BasicQualifiedValue(each.endsWith("datatype") ? "Int2" : each.endsWith("source") ? "memory" : (Object) 7,
                QualityCode.Good, new Date(each.contains("late") ? 1100 : 900))).toList())).when(provider).readAsync(anyList(), any(SecurityContext.class));
        // What is stored counts, which for a scaled tag is another number than it reads.
        TagConfigurationModel now = mock(TagConfigurationModel.class);
        TagConfigurationModel late = mock(TagConfigurationModel.class);
        when(now.getPath()).thenReturn(TagRouteHandler.parse("[default]i/m"));
        when(late.getPath()).thenReturn(TagRouteHandler.parse("[default]late/m"));
        doReturn(CompletableFuture.completedFuture(List.of(now, late))).when(provider).getTagConfigsAsync(anyList(), anyBoolean(), anyBoolean());
        JsonElement had = new JsonPrimitive(70000);
        var stored = TagUtilities.stringToJson("{\"name\":\"m\",\"tagType\":\"AtomicTag\",\"value\":70}").getAsJsonObject();
        try (MockedStatic<TagUtilities> utilities = mockStatic(TagUtilities.class, CALLS_REAL_METHODS)) {
            utilities.when(() -> TagUtilities.toJsonObject(any(TagConfigurationModel.class))).thenReturn(stored);
            assertThat(OwnValues.changed(provider, Map.of("[default]i/m", had, "[default]late/m", had, "[default]i/fits", new JsonPrimitive(5)), null, 1000, null))
                .containsExactly("'i/m' had 70000 of its own, which Int2 does not hold, and has 70 now");
        }
    }
}

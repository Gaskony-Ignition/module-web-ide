package com.gaskony.scriptide.gateway.routes;

import static org.assertj.core.api.Assertions.assertThat;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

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
}

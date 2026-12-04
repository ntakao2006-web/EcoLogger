package jp.ecorun.logger.operate

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.fail
import org.junit.Test

class PairCodeTest {
    private val key = "0123456789abcdef0123456789ABCDEF"

    @Test fun readsThePcQr() {
        val c = PairCode.parse("https://example.test/live/home?room=car1#k=$key")
        assertEquals("https://example.test/live/home?room=car1", c.page)
        assertEquals(key.lowercase(), c.secret)
        assertEquals("example.test", c.host)
        assertEquals("car1", c.room)
        assertEquals("https://example.test/live/home?room=car1#k=${key.lowercase()}", c.firstUrl())
    }

    @Test fun keepsOtherParametersOfTheHomeUrl() {
        val c = PairCode.parse("  https://example.test/live/home?room=pit%201&sheet=clock#k=$key\n")
        assertEquals("https://example.test/live/home?room=pit%201&sheet=clock", c.page)
        assertEquals("pit 1", c.room)
    }

    @Test fun acceptsAPageWithoutTheSecret() {
        val c = PairCode.parse("https://example.test/live/home?room=car1")
        assertNull(c.secret)
        assertEquals(c.page, c.firstUrl())
    }

    @Test fun roomDefaultsLikeThePage() {
        assertEquals("home-test", PairCode.parse("https://example.test/home").room)
    }

    @Test fun httpOnlyOnThisMachine() {
        assertEquals("127.0.0.1", PairCode.parse("http://127.0.0.1:3002/home?room=dev#k=$key").host)
        assertEquals("localhost", PairCode.parse("http://localhost:3002/home?room=dev").host)
        refused("http://example.test/live/home?room=car1#k=$key", "https のアドレスではありません")
    }

    @Test fun refusesOtherQrs() {
        refused("ELCFG1|name=car2", PairCode.NOT_OURS)
        refused("https://example.test/live/laps?room=car1", PairCode.NOT_OURS)
        refused("https://example.test/homework", PairCode.NOT_OURS)
        refused("hello", PairCode.NOT_OURS)
        refused("ftp://example.test/home", PairCode.NOT_OURS)
    }

    @Test fun refusesABrokenSecret() {
        refused("https://example.test/live/home?room=car1#k=xyz", "合言葉の形がおかしいQRです")
        refused("https://example.test/live/home?room=car1#k=abc", "合言葉の形がおかしいQRです")
    }

    private fun refused(text: String, why: String) {
        try { PairCode.parse(text); fail("読めてしまった: $text") } catch (e: IllegalArgumentException) { assertEquals(why, e.message) }
    }
}

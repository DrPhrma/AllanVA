package com.drphrma.allanva

import org.junit.Assert.assertEquals
import org.junit.Test

class ExampleUnitTest {
    @Test
    fun applicationId_isStable() {
        assertEquals("com.drphrma.allanva", BuildConfig.APPLICATION_ID)
    }
}

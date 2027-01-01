package dev.droidworks.probe;

import android.app.Instrumentation;
import android.os.Bundle;

public final class Probe extends Instrumentation {
    public static String greeting() {
        return "before";
    }

    @Override public void onCreate(Bundle args) {
        Bundle result = new Bundle();
        result.putString("greeting", greeting());
        finish(-1, result);
    }
}

package app.soul.lbsearch;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(LbChallengePlugin.class);
        super.onCreate(savedInstanceState);
    }
}

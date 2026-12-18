package com.vivotws.companion

import android.Manifest
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Headphones
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.TouchApp
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.vivotws.companion.bluetooth.PairedBtDevice
import com.vivotws.protocol.*

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = Color(0xFF4F8CFF),
                    secondary = Color(0xFF34D399),
                    background = Color(0xFF0B0F17),
                    surface = Color(0xFF151C28),
                    surfaceVariant = Color(0xFF1E2738),
                )
            ) {
                VivoTwsApp()
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun VivoTwsApp(vm: TwsViewModel = viewModel()) {
    val state by vm.earbudState.collectAsState()
    val paired by vm.pairedDevices.collectAsState()
    val connectingAddr by vm.connectingAddress.collectAsState()
    val bleBroadcasts by vm.bleBroadcasts.collectAsState()
    val bleScanning by vm.bleScanning.collectAsState()
    val statusMsg by vm.statusMessage.collectAsState()

    var selectedTab by remember { mutableIntStateOf(0) }
    val snackbarHostState = remember { SnackbarHostState() }
    val images = remember(state.modelConfig?.model) { vm.loadEarbudImages(state.modelConfig) }

    val permLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { vm.scanPairedAndAudio(autoConnectIfFound = true) }

    LaunchedEffect(Unit) {
        val perms = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(Manifest.permission.BLUETOOTH_CONNECT, Manifest.permission.BLUETOOTH_SCAN)
        } else {
            arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        permLauncher.launch(perms)
    }

    LaunchedEffect(statusMsg) {
        statusMsg?.let {
            snackbarHostState.showSnackbar(it, duration = SnackbarDuration.Short)
            vm.clearStatusMessage()
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            text = if (state.connected) state.deviceName else "vivo 耳機小幫手",
                            fontWeight = FontWeight.Bold,
                            fontSize = 19.sp,
                        )
                        val subText = when {
                            connectingAddr != null -> "正在連線耳機..."
                            state.connected -> "已連線 · ${state.audioCodecSummary.codecName}"
                            else -> "未連線"
                        }
                        Text(
                            text = subText,
                            fontSize = 12.sp,
                            color = if (state.connected) MaterialTheme.colorScheme.secondary
                            else MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                },
                actions = {
                    if (state.connected) {
                        IconButton(onClick = { vm.scanPairedAndAudio() }) {
                            Icon(Icons.Default.Refresh, contentDescription = "重新整理")
                        }
                        TextButton(onClick = { vm.disconnect() }) {
                            Text("中斷連線")
                        }
                    }
                },
            )
        },
        snackbarHost = { SnackbarHost(snackbarHostState) },
        bottomBar = {
            NavigationBar {
                val tabs = listOf(
                    "耳機" to Icons.Default.Headphones,
                    "音效降噪" to Icons.Default.Tune,
                    "觸控手勢" to Icons.Default.TouchApp,
                    "雙裝置" to Icons.Default.Devices,
                )
                tabs.forEachIndexed { idx, (label, icon) ->
                    NavigationBarItem(
                        selected = selectedTab == idx,
                        onClick = { selectedTab = idx },
                        icon = { Icon(icon, contentDescription = label) },
                        label = { Text(label, fontSize = 12.sp) },
                    )
                }
            }
        },
    ) { padding ->
        Box(modifier = Modifier.padding(padding).fillMaxSize()) {
            when (selectedTab) {
                0 -> HomeConnectTab(vm, state, images, paired, connectingAddr, bleBroadcasts.values.toList(), bleScanning)
                1 -> SoundAndAncTab(vm, state, connectingAddr != null)
                2 -> TouchGestureTab(vm, state, connectingAddr != null)
                3 -> DualConnectionTab(vm, state, connectingAddr != null)
            }
        }
    }
}

@Composable
private fun DisconnectedBanner(
    isConnecting: Boolean,
    onConnectClick: () -> Unit,
    onDemoClick: () -> Unit,
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF262038)),
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                text = if (isConnecting) "正在連線至耳機，請稍候..." else "尚未連線至耳機",
                fontWeight = FontWeight.Bold,
                fontSize = 15.sp,
            )
            Text(
                text = "請確認耳機已從充電盒取出並連上手機藍牙，再點擊下方按鈕連線。",
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = onConnectClick, enabled = !isConnecting) {
                    Text(if (isConnecting) "連線中..." else "立即連線耳機")
                }
                OutlinedButton(onClick = onDemoClick, enabled = !isConnecting) {
                    Text("試用體驗模式")
                }
            }
        }
    }
}

@Composable
private fun HomeConnectTab(
    vm: TwsViewModel,
    state: EarbudState,
    images: EarbudImages,
    paired: List<PairedBtDevice>,
    connectingAddr: String?,
    bleList: List<BleFastPairBroadcast>,
    bleScanning: Boolean,
) {
    val codec = state.audioCodecSummary
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        // Hero Battery Card when connected
        if (state.connected) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceEvenly,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        EarbudBatteryColumn(
                            label = "左耳",
                            pct = state.battery.left,
                            charging = state.battery.leftCharging,
                            wearing = state.earWear.leftInEar,
                            bitmap = images.left,
                        )
                        EarbudBatteryColumn(
                            label = "右耳",
                            pct = state.battery.right,
                            charging = state.battery.rightCharging,
                            wearing = state.earWear.rightInEar,
                            bitmap = images.right,
                        )
                        EarbudBatteryColumn(
                            label = "充電盒",
                            pct = state.battery.box,
                            charging = state.battery.boxCharging,
                            wearing = false,
                            bitmap = null,
                        )
                    }
                    if (state.version.firmwareDisplay != "--") {
                        Text(
                            text = "韌體版本：${state.version.firmwareDisplay}",
                            fontSize = 12.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }

        // Current Audio Codec & Bitrate Card
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("目前音訊編碼與位元率", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    Text(
                        text = codec.source,
                        fontSize = 12.sp,
                        color = MaterialTheme.colorScheme.secondary,
                    )
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Column {
                        Text("音訊編碼", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text(codec.codecName, fontWeight = FontWeight.Bold, fontSize = 22.sp)
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        Text("傳輸位元率", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text(codec.btBitrate, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
                    }
                }
                if (codec.formatDisplay != "--") {
                    Text(
                        text = "音訊格式：${codec.formatDisplay}" +
                            if (codec.pcmBitrateKbps > 0) "（PCM ${codec.pcmBitrateKbps} kbps）" else "",
                        fontSize = 13.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (codec.supportedCodecs.isNotEmpty()) {
                    Text(
                        text = "耳機支援編碼：${codec.supportedCodecs.joinToString(" / ")}",
                        fontSize = 12.sp,
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
            }
        }

        // Paired Bluetooth Earbuds List
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("我的藍牙裝置", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    TextButton(onClick = { vm.scanPairedAndAudio() }) { Text("重新整理") }
                }

                if (paired.isEmpty()) {
                    Text(
                        "尚未找到已配對的藍牙裝置，請先至系統「設定 → 藍牙」配對耳機。",
                        fontSize = 13.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }

                paired.forEach { dev ->
                    val isCurrent = state.connected && !state.simulator &&
                        state.deviceAddress.equals(dev.address, ignoreCase = true)
                    val isThisConnecting = connectingAddr.equals(dev.address, ignoreCase = true)

                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(12.dp))
                            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.45f))
                            .padding(horizontal = 14.dp, vertical = 12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(dev.name, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                                if (dev.isVivoTws) {
                                    Badge(containerColor = MaterialTheme.colorScheme.primary) {
                                        Text("vivo 耳機", color = Color.White)
                                    }
                                }
                            }
                            Text(
                                text = when {
                                    isCurrent -> "已連線控制中"
                                    dev.isSystemConnected -> "系統藍牙已連線 · 點擊右側連線控制"
                                    else -> "未連線"
                                },
                                fontSize = 12.sp,
                                color = if (isCurrent || dev.isSystemConnected) MaterialTheme.colorScheme.secondary
                                else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }

                        if (isCurrent) {
                            OutlinedButton(onClick = { vm.disconnect() }) { Text("中斷") }
                        } else {
                            Button(
                                onClick = { vm.connectDevice(dev.address) },
                                enabled = connectingAddr == null,
                            ) {
                                if (isThisConnecting) {
                                    CircularProgressIndicator(
                                        modifier = Modifier.size(16.dp),
                                        strokeWidth = 2.dp,
                                        color = Color.White,
                                    )
                                    Spacer(Modifier.width(6.dp))
                                    Text("連線中")
                                } else {
                                    Text("連線")
                                }
                            }
                        }
                    }
                }
            }
        }

        // BLE Case-Open Battery Listener
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("開盒電量偵測", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    OutlinedButton(onClick = { vm.toggleBleScan() }) {
                        Text(if (bleScanning) "停止偵測" else "開始偵測")
                    }
                }
                if (bleList.isEmpty()) {
                    Text(
                        "打開附近耳機充電盒蓋，無須連線即可查看即時電量。",
                        fontSize = 12.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else {
                    bleList.forEach { b ->
                        Text(
                            "${b.modelName} · 左耳 ${b.leftBattery}% / 右耳 ${b.rightBattery}% / 充電盒 ${b.boxBattery}%",
                            fontSize = 13.sp,
                        )
                    }
                }
            }
        }

        // Experience / Demo Mode
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("離線體驗模式", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                Text(
                    "手邊沒有耳機時，可開啟體驗模式預覽所有音效與降噪功能。",
                    fontSize = 12.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { vm.connectSimulator(120) }) { Text("體驗 vivo TWS 4") }
                    OutlinedButton(onClick = { vm.connectSimulator(128) }) { Text("體驗 TWS 4 Hi-Fi") }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SoundAndAncTab(vm: TwsViewModel, state: EarbudState, isConnecting: Boolean) {
    var renameInput by remember(state.deviceName) { mutableStateOf(state.deviceName) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        if (!state.connected) {
            DisconnectedBanner(
                isConnecting = isConnecting,
                onConnectClick = { vm.connectPrimaryVivoOrPrompt() },
                onDemoClick = { vm.connectSimulator(120) },
            )
        }

        // Noise Control
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("環境音與降噪", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    if (state.noiseWearBothWarning) {
                        Text("請配戴雙耳以開啟降噪", fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(NoiseMode.ANC, NoiseMode.OFF, NoiseMode.TRANSPARENCY).forEach { m ->
                        FilterChip(
                            selected = state.connected && state.noiseMode == m,
                            onClick = { vm.setNoiseControl(m, state.ancDepth, state.transparentEffect) },
                            label = { Text(m.label) },
                        )
                    }
                }
                if (state.noiseMode == NoiseMode.ANC) {
                    Text("降噪模式", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf(
                            AncDepth.DEEP, AncDepth.NORMAL, AncDepth.MILD,
                            AncDepth.SMART, AncDepth.AIRPLANE, AncDepth.METRO, AncDepth.OFFICE,
                        ).forEach { d ->
                            FilterChip(
                                selected = state.connected && state.ancDepth == d,
                                onClick = { vm.setNoiseControl(NoiseMode.ANC, d, state.transparentEffect) },
                                label = { Text(d.label) },
                            )
                        }
                    }
                }
                if (state.noiseMode == NoiseMode.TRANSPARENCY) {
                    Text("通透模式效果", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TransparentEffect.entries.forEach { t ->
                            FilterChip(
                                selected = state.connected && state.transparentEffect == t,
                                onClick = { vm.setNoiseControl(NoiseMode.TRANSPARENCY, state.ancDepth, t) },
                                label = { Text(t.label) },
                            )
                        }
                    }
                }
                HorizontalDivider()
                SwitchRow("抗風噪", "降低戶外騎車或強風環境的風切聲", state.windNoiseReduction) {
                    vm.setWindNoise(it)
                }
            }
        }

        // DeepX Sound Effect (Monster Sound included cleanly!)
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("DeepX 立體聲效", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AudioEffect.entries.forEach { eq ->
                        FilterChip(
                            selected = state.connected && state.audioEffect == eq,
                            onClick = { vm.setAudioEffect(eq) },
                            label = { Text(eq.label) },
                        )
                    }
                }

                HorizontalDivider()
                Text("空間音訊", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SpatialAudioMode.entries.forEach { sm ->
                        FilterChip(
                            selected = state.connected && state.spatialAudioMode == sm,
                            onClick = { vm.setSpatialAudio(sm) },
                            label = { Text(sm.label) },
                        )
                    }
                }

                HorizontalDivider()
                SwitchRow("遊戲低延遲", "縮短影音與遊戲聲音延遲", state.lowLatencyGaming) {
                    vm.setLowLatencyGaming(it)
                }

                HorizontalDivider()
                Text("高音質編碼偏好", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AudioCodecCatalog.SPECS.values.forEach { spec ->
                        FilterChip(
                            selected = state.connected && state.hqCodecPreference == spec.code,
                            onClick = { vm.setHqCodecPreference(spec.code) },
                            label = { Text(spec.name) },
                        )
                    }
                }
            }
        }

        // Smart Features & Tools
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("更多耳機設定", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                SwitchRow("入耳配戴檢測", "取下耳機自動暫停，戴上恢復播放", state.wearMonitor) {
                    vm.setWearMonitor(it)
                }
                SwitchRow("開盒自動播放", null, state.autoPlay) {
                    vm.setAutoPlay(it)
                }
                SwitchRow("聽力保護", "限制過高音量以保護聽力", state.hearingProtection) {
                    vm.setHearingProtection(it)
                }

                HorizontalDivider()
                Text("尋找耳機與檢測", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { vm.setRing(true) }) { Text("播放尋找音") }
                    OutlinedButton(onClick = { vm.setRing(false) }) { Text("停止") }
                    OutlinedButton(onClick = { vm.startFitTest() }) { Text("耳塞貼合度檢測") }
                }

                if (state.fitTestStatus == 2) {
                    val lOk = if (state.fitTestLeft == 0) "良好" else "建議調整"
                    val rOk = if (state.fitTestRight == 0) "良好" else "建議調整"
                    Text("貼合度結果：左耳 $lOk · 右耳 $rOk", fontSize = 12.sp, color = MaterialTheme.colorScheme.secondary)
                }

                HorizontalDivider()
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedTextField(
                        value = renameInput,
                        onValueChange = { renameInput = it },
                        label = { Text("耳機名稱") },
                        modifier = Modifier.weight(1f),
                        singleLine = true,
                    )
                    Button(onClick = { vm.renameEarbuds(renameInput) }) { Text("儲存") }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TouchGestureTab(vm: TwsViewModel, state: EarbudState, isConnecting: Boolean) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        if (!state.connected) {
            DisconnectedBanner(
                isConnecting = isConnecting,
                onConnectClick = { vm.connectPrimaryVivoOrPrompt() },
                onDemoClick = { vm.connectSimulator(120) },
            )
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("雙擊耳機", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                Text("左耳", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    DoubleClickAction.entries.forEach { a ->
                        FilterChip(
                            selected = state.connected && state.doubleClickLeft == a,
                            onClick = { vm.setDoubleClick(false, a) },
                            label = { Text(a.label) },
                        )
                    }
                }
                Text("右耳", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    DoubleClickAction.entries.forEach { a ->
                        FilterChip(
                            selected = state.connected && state.doubleClickRight == a,
                            onClick = { vm.setDoubleClick(true, a) },
                            label = { Text(a.label) },
                        )
                    }
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("長按耳機柄", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                Text("左耳", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    LongPressAction.entries.forEach { a ->
                        FilterChip(
                            selected = state.connected && state.longPressLeft == a,
                            onClick = { vm.setLongPress(a, state.longPressRight) },
                            label = { Text(a.label) },
                        )
                    }
                }
                Text("右耳", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    LongPressAction.entries.forEach { a ->
                        FilterChip(
                            selected = state.connected && state.longPressRight == a,
                            onClick = { vm.setLongPress(state.longPressLeft, a) },
                            label = { Text(a.label) },
                        )
                    }
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("三擊耳機", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                Text("左耳", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    TriplePressAction.entries.forEach { a ->
                        FilterChip(
                            selected = state.connected && state.triplePressLeft == a,
                            onClick = { vm.setTriplePress(a, state.triplePressRight) },
                            label = { Text(a.label) },
                        )
                    }
                }
                Text("右耳", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    TriplePressAction.entries.forEach { a ->
                        FilterChip(
                            selected = state.connected && state.triplePressRight == a,
                            onClick = { vm.setTriplePress(state.triplePressLeft, a) },
                            label = { Text(a.label) },
                        )
                    }
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("滑動調節音量", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    VolumeSlideMode.entries.forEach { m ->
                        FilterChip(
                            selected = state.connected && state.volumeSlide == m,
                            onClick = { vm.setVolumeSlide(m) },
                            label = { Text(m.label) },
                        )
                    }
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("按壓快捷操作", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                val mask = state.quickTouchMask
                SwitchRow("按一下播放 / 暫停", null, (mask and 0x04) != 0) {
                    vm.setQuickTouchMask(if (it) mask or 0x04 else mask and 0x04.inv())
                }
                SwitchRow("來電按一下接聽 / 掛斷", null, (mask and 0x02) != 0) {
                    vm.setQuickTouchMask(if (it) mask or 0x02 else mask and 0x02.inv())
                }
                SwitchRow("來電長按拒接", null, (mask and 0x01) != 0) {
                    vm.setQuickTouchMask(if (it) mask or 0x01 else mask and 0x01.inv())
                }
            }
        }
    }
}

@Composable
private fun DualConnectionTab(vm: TwsViewModel, state: EarbudState, isConnecting: Boolean) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        if (!state.connected) {
            DisconnectedBanner(
                isConnecting = isConnecting,
                onConnectClick = { vm.connectPrimaryVivoOrPrompt() },
                onDemoClick = { vm.connectSimulator(120) },
            )
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                SwitchRow(
                    title = "雙裝置同時連線",
                    subtitle = "允許耳機同時連接兩台裝置（例如手機與電腦）並自動切換音訊",
                    checked = state.dualConnectionEnabled,
                ) { vm.setDualEnabled(it) }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("已配對的連線裝置", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                if (state.dualDevices.isEmpty()) {
                    Text(
                        "連線耳機並開啟雙裝置連線後，這裡會顯示可切換的裝置清單。",
                        fontSize = 13.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else {
                    state.dualDevices.forEach { d ->
                        Row(
                            Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text(d.name, fontWeight = FontWeight.SemiBold)
                                Text(
                                    text = if (d.connected) "已連線" else "未連線",
                                    fontSize = 12.sp,
                                    color = if (d.connected) MaterialTheme.colorScheme.secondary
                                    else MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                            OutlinedButton(onClick = { vm.setDualDeviceConnect(d.mac, !d.connected) }) {
                                Text(if (d.connected) "中斷" else "連線")
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun EarbudBatteryColumn(
    label: String,
    pct: Int,
    charging: Boolean,
    wearing: Boolean,
    bitmap: ImageBitmap?,
) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
        if (bitmap != null) {
            Image(
                bitmap = bitmap,
                contentDescription = label,
                modifier = Modifier.size(56.dp),
                contentScale = ContentScale.Fit,
            )
        }
        Text(label, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(
            text = if (pct >= 0) "$pct%" else "--",
            fontSize = 22.sp,
            fontWeight = FontWeight.Bold,
        )
        val tag = when {
            charging -> "充電中 ⚡"
            wearing -> "配戴中"
            else -> null
        }
        if (tag != null) {
            Text(tag, fontSize = 11.sp, color = MaterialTheme.colorScheme.secondary)
        }
    }
}

@Composable
private fun SwitchRow(
    title: String,
    subtitle: String? = null,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(title, fontSize = 15.sp, fontWeight = FontWeight.Medium)
            if (subtitle != null) {
                Text(subtitle, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}

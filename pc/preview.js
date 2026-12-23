// Local dashboard preview. State belongs to this tab and resets on reload.
(() => {
  const mode = location.search.slice(1);
  const demo = document.createElement('div');
  demo.className = 'row muted';
  demo.style.marginBottom = '1rem';
  demo.innerHTML = '<span>Demo · Reload to reset</span><select style="width:auto" aria-label="Preview scenario">'+
    '<option value="">Dashboard</option><option value="machine">Machine &amp; clock</option>'+
    '<option value="setup">Wi-Fi setup</option><option value="clock">Clock unset</option>'+
    '<option value="empty">No rules</option></select>';
  document.body.prepend(demo);
  const scenario = demo.querySelector('select');
  scenario.value = mode;
  scenario.onchange = () => location.assign(scenario.value ? '?' + scenario.value : '/');
  document.querySelector('#f details').open = mode === 'machine';
  document.querySelector('#pw').placeholder = 'Demo only · Use a made-up password';
  document.querySelector('#hosted_link a').href = '/';

  const state = {
    ap_name:'cafe-shel-shabbat', ap_ip:mode === 'setup' ? location.hostname : null,
    mode:'sta', ip:'10.0.0.3', ssid:'Home', known:['Home','Studio'],
    clock_set:mode !== 'clock', sync_if_unset:true, ntp_error:'Timeout', tz_name:'Asia/Jerusalem', tz_offset_min:120,
    status_led:'WS2812-D5', espresso_pin:'D1', output_mode:'active_low', warmup_s:30,
    max_rules:8, wake_time:'07:00',
    rules:mode === 'empty' ? [] : [
      {name:'Morning coffee',time:'07:15',drink:'espresso',days:['chol','erev_shabbat','erev_chag'],enabled:true},
      {name:'Shabbat morning',time:'09:30',drink:'lungo',days:['shabbat','chag'],enabled:true},
      {name:'',time:'15:00',drink:'espresso',days:['shabbat'],enabled:false}
    ]
  };
  const visible = [
    {ssid:'Home',rssi:-39,secure:true},
    {ssid:'Kitchen',rssi:-55,secure:true},
    {ssid:'Guest',rssi:-73,secure:false}
  ];
  function reply(value,status=200) {
    return new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
  }
  window.fetch = async (path, {method='GET',body,signal}={}) => {
    await new Promise(resolve => setTimeout(resolve,path === '/wifi' ? 650 : 120));
    if(signal?.aborted) throw new DOMException('Canceled','AbortError');
    const data = body ? JSON.parse(body) : {};
    if(path === '/api'){
      if(data.now) state.clock_set = true;
      else Object.assign(state,data);
      const date = new Date(Date.now()+state.tz_offset_min*60000);
      return reply({...state,ok:true,device_time:date.toISOString().slice(0,19).replace('T',' ')});
    }
    if(path === '/scan') return reply(visible);
    if(path === '/wifi/ap'){
      state.ap_ip = location.hostname;
      return reply({ap_ip:state.ap_ip});
    }
    if(path === '/wifi' && method === 'DELETE'){
      const restart = data.ssid === state.ssid;
      state.known = state.known.filter(name => name !== data.ssid);
      if(restart) state.ssid = '';
      return reply({known:state.known,restart});
    }
    if(path === '/wifi' && method === 'POST'){
      const saved = state.known.includes(data.ssid);
      if(!data.open && !(saved && !data.password) && data.password.length < 8)
        return reply({error:'Demo secured networks accept any 8 or more characters.'},422);
      if(!saved) state.known.push(data.ssid);
      state.ssid = visible.find(n => state.known.includes(n.ssid))?.ssid || data.ssid;
      return reply({ok:true});
    }
    return reply({error:'Unknown preview request'},404);
  };
})();

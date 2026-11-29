const assert = require('assert');
const {makeEnv} = require('./play_vm.cjs');

const info = {public_key:'a2tra2tra2s',devices:[],following:[],email:false};
function fixture() {
  const page = makeEnv();
  page.load('play.js');
  const box = page.el('#notify-body');
  page.el('#account-dlg').querySelector = selector => page.el(selector);
  box.querySelector = selector => box.innerHTML.includes(`id="${selector.slice(1)}"`) ? page.el(selector) : null;
  page.stub(() => info);
  page.env.window.isSecureContext = true;
  page.env.window.PushManager = function() {};
  page.env.Notification = page.env.window.Notification = {permission:'default', requestPermission:async()=> 'denied'};
  return {page, box};
}

(async()=>{
  {
    const {page,box}=fixture();
    page.env.navigator.serviceWorker={getRegistration:async()=>{throw Error('Service worker storage unavailable');}};
    await page.run('notifySection({admin:false})');
    assert(box.innerHTML.includes('Service worker storage unavailable'), 'SW lookup failures must render an error instead of rejecting');
  }
  {
    const {page,box}=fixture();
    delete page.env.window.PushManager;
    await page.run('notifySection({admin:false})');
    assert(box.innerHTML.includes("This browser can't show notifications"));
    assert(box.innerHTML.includes('Nobody yet.'));
  }
  {
    const {page,box}=fixture();
    page.env.navigator.serviceWorker={getRegistration:async()=>null};
    page.env.Notification.permission='denied';
    await page.run('notifySection({admin:false})');
    assert(box.innerHTML.includes('blocked for this site'));
    assert(!box.querySelector('#push-on') || box.innerHTML.includes('disabled'), 'denied permission must not offer an enabled subscribe button');
  }
  {
    const {page}=fixture();
    let permissionAsked=false, registered=false;
    page.env.Notification.requestPermission=async()=>{permissionAsked=true;return 'denied';};
    page.env.navigator.serviceWorker={getRegistration:async()=>null,register:async()=>{registered=true;throw Error('must ask permission first');}};
    await page.run('notifySection({admin:false})');
    await page.el('#push-on').onclick();
    assert(permissionAsked && !registered, 'ask permission directly from the click before asynchronous service-worker work');
    assert(page.el('#push-error').textContent.includes("didn't allow"));
    assert(!page.calls.api.some(c=>c[0]==='POST'));
  }
  {
    const {page}=fixture();
    delete page.env.window.PushManager;
    page.stub(()=>({...info,email:true,email_friends:true,mail_ready:true,
      servers:[{id:'one',name:'One',pack_email:false},{id:'two',name:'Two',pack_email:false}]}));
    await page.run('notifySection({admin:false})');
    page.el('#email-friends').checked=false;
    await page.el('#email-friends').onchange();
    assert.strictEqual(page.calls.api.at(-1)[2].email_friends,false);
    page.el('#email-pack-server').value='two';
    page.el('#email-pack-server').onchange();
    page.el('#email-pack').checked=true;
    await page.el('#email-pack').onchange();
    assert.strictEqual(JSON.stringify(page.calls.api.at(-1)),JSON.stringify(['POST','/api/play/notifications',{pack_server:'two',pack_email:true}]));
  }
  console.log('PASS: player push unsupported, denied, empty follows and service-worker error states');
})().catch(e=>{console.error(e);process.exit(1);});
